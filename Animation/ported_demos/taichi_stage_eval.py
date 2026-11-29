"""Taichi numeric kernels for optional CPU projection and sweep stages."""

import numpy as np
import taichi as ti


MAX_POLYGON_VERTICES = 32
MAX_CLIPPED_VERTICES = 64
MAX_BROAD_PHASE_POLYGONS = 8192
MAX_BROAD_PHASE_PAIRS = 1_000_000


@ti.kernel
def project_polygon_batch(
    world_points: ti.types.ndarray(ndim=3),
    vertex_counts: ti.types.ndarray(dtype=ti.i32, ndim=1),
    cull_normals: ti.types.ndarray(ndim=2),
    cull_flags: ti.types.ndarray(dtype=ti.i32, ndim=1),
    camera_params: ti.types.ndarray(ndim=1),
    camera_points: ti.types.ndarray(ndim=3),
    screen_points: ti.types.ndarray(ndim=3),
    screen_counts: ti.types.ndarray(dtype=ti.i32, ndim=1),
    average_depths: ti.types.ndarray(ndim=1),
    statuses: ti.types.ndarray(dtype=ti.i32, ndim=1),
):
    for row in range(vertex_counts.shape[0]):
        count = vertex_counts[row]
        statuses[row] = 0
        screen_counts[row] = 0
        culled = False
        if count >= 3 and count <= MAX_POLYGON_VERTICES and cull_flags[row] != 0:
            # Same accumulation and dot-product order as CpuRenderer3D._is_face_visible.
            sum_x = 0.0
            sum_y = 0.0
            sum_z = 0.0
            for index in range(count):
                sum_x += world_points[row, index, 0]
                sum_y += world_points[row, index, 1]
                sum_z += world_points[row, index, 2]
            vertex_total = ti.cast(count, ti.f64)
            eye_x = camera_params[14] - sum_x / vertex_total
            eye_y = camera_params[15] - sum_y / vertex_total
            eye_z = camera_params[16] - sum_z / vertex_total
            facing = cull_normals[row, 0] * eye_x + cull_normals[row, 1] * eye_y
            facing = facing + cull_normals[row, 2] * eye_z
            if not facing > 1e-6:
                culled = True
                statuses[row] = 2
        if count < 3 or count > MAX_POLYGON_VERTICES:
            statuses[row] = -1
        elif not culled:
            target_x, target_y, target_z = camera_params[0], camera_params[1], camera_params[2]
            cos_yaw, sin_yaw = camera_params[3], camera_params[4]
            cos_pitch, sin_pitch = camera_params[5], camera_params[6]
            distance, center_x, center_y = camera_params[7], camera_params[8], camera_params[9]
            focal, width, height = camera_params[10], camera_params[11], camera_params[12]
            near = camera_params[13]

            near_points = ti.Matrix.zero(ti.f64, MAX_CLIPPED_VERTICES, 3)
            near_count = 0
            previous = ti.Vector.zero(ti.f64, 3)
            previous_inside = False

            for axis in ti.static(range(3)):
                previous[axis] = 0.0
            previous_index = count - 1
            dx = world_points[row, previous_index, 0] - target_x
            dy = world_points[row, previous_index, 1] - target_y
            dz = world_points[row, previous_index, 2] - target_z
            rotated_x = cos_yaw * dx - sin_yaw * dy
            rotated_y = sin_yaw * dx + cos_yaw * dy
            previous[0] = rotated_x
            previous[1] = cos_pitch * rotated_y - sin_pitch * dz
            previous[2] = distance - sin_pitch * rotated_y - cos_pitch * dz
            previous_inside = previous[2] >= near

            for index in range(count):
                dx = world_points[row, index, 0] - target_x
                dy = world_points[row, index, 1] - target_y
                dz = world_points[row, index, 2] - target_z
                rotated_x = cos_yaw * dx - sin_yaw * dy
                rotated_y = sin_yaw * dx + cos_yaw * dy
                current = ti.Vector([
                    rotated_x,
                    cos_pitch * rotated_y - sin_pitch * dz,
                    distance - sin_pitch * rotated_y - cos_pitch * dz,
                ])
                camera_points[row, index, 0] = current[0]
                camera_points[row, index, 1] = current[1]
                camera_points[row, index, 2] = current[2]
                current_inside = current[2] >= near
                if current_inside != previous_inside:
                    amount = (near - previous[2]) / (current[2] - previous[2])
                    if near_count >= MAX_CLIPPED_VERTICES:
                        statuses[row] = -1
                    else:
                        near_points[near_count, 0] = previous[0] + amount * (current[0] - previous[0])
                        near_points[near_count, 1] = previous[1] + amount * (current[1] - previous[1])
                        near_points[near_count, 2] = near
                        near_count += 1
                if current_inside:
                    if near_count >= MAX_CLIPPED_VERTICES:
                        statuses[row] = -1
                    else:
                        near_points[near_count, 0] = current[0]
                        near_points[near_count, 1] = current[1]
                        near_points[near_count, 2] = current[2]
                        near_count += 1
                previous = current
                previous_inside = current_inside

            if statuses[row] >= 0:
                depth_sum = 0.0
                for index in range(near_count):
                    depth_sum += near_points[index, 2]
                if near_count >= 3:
                    average_depths[row] = depth_sum / near_count

                clip_a = ti.Matrix.zero(ti.f64, MAX_CLIPPED_VERTICES, 2)
                clip_b = ti.Matrix.zero(ti.f64, MAX_CLIPPED_VERTICES, 2)
                clip_count = near_count
                for index in range(near_count):
                    # Match Camera3D.camera_to_screen operation order for bit-identical output.
                    scale = focal / near_points[index, 2]
                    clip_a[index, 0] = center_x + near_points[index, 0] * scale
                    clip_a[index, 1] = center_y + near_points[index, 1] * scale

                for boundary_index in ti.static(range(4)):
                    boundary = 0.0
                    axis = 0
                    keep_greater = True
                    if boundary_index == 0:
                        boundary, axis, keep_greater = 0.0, 0, True
                    elif boundary_index == 1:
                        boundary, axis, keep_greater = width, 0, False
                    elif boundary_index == 2:
                        boundary, axis, keep_greater = 0.0, 1, True
                    else:
                        boundary, axis, keep_greater = height, 1, False

                    output_count = 0
                    if clip_count > 0:
                        previous_x = clip_a[clip_count - 1, 0]
                        previous_y = clip_a[clip_count - 1, 1]
                        previous_coordinate = previous_x if axis == 0 else previous_y
                        previous_inside = previous_coordinate >= boundary if keep_greater else previous_coordinate <= boundary
                        for index in range(clip_count):
                            current_x = clip_a[index, 0]
                            current_y = clip_a[index, 1]
                            current_coordinate = current_x if axis == 0 else current_y
                            current_inside = current_coordinate >= boundary if keep_greater else current_coordinate <= boundary
                            if current_inside != previous_inside:
                                denominator = current_coordinate - previous_coordinate
                                amount = (boundary - previous_coordinate) / denominator
                                if output_count >= MAX_CLIPPED_VERTICES:
                                    statuses[row] = -1
                                else:
                                    clip_b[output_count, 0] = previous_x + amount * (current_x - previous_x)
                                    clip_b[output_count, 1] = previous_y + amount * (current_y - previous_y)
                                    output_count += 1
                            if current_inside:
                                if output_count >= MAX_CLIPPED_VERTICES:
                                    statuses[row] = -1
                                else:
                                    clip_b[output_count, 0] = current_x
                                    clip_b[output_count, 1] = current_y
                                    output_count += 1
                            previous_x, previous_y = current_x, current_y
                            previous_coordinate = current_coordinate
                            previous_inside = current_inside
                    clip_count = output_count
                    for index in range(output_count):
                        clip_a[index, 0] = clip_b[index, 0]
                        clip_a[index, 1] = clip_b[index, 1]

                if statuses[row] >= 0:
                    # Port of math3d.clean_polygon with identical comparison/arithmetic order.
                    epsilon = camera_params[17]
                    cleaned_count = 0
                    for index in range(clip_count):
                        keep = cleaned_count == 0
                        if not keep:
                            keep = (
                                ti.abs(clip_a[index, 0] - clip_b[cleaned_count - 1, 0]) > epsilon
                                or ti.abs(clip_a[index, 1] - clip_b[cleaned_count - 1, 1]) > epsilon
                            )
                        if keep:
                            clip_b[cleaned_count, 0] = clip_a[index, 0]
                            clip_b[cleaned_count, 1] = clip_a[index, 1]
                            cleaned_count += 1
                    if (
                        cleaned_count >= 2
                        and ti.abs(clip_b[0, 0] - clip_b[cleaned_count - 1, 0]) <= epsilon
                        and ti.abs(clip_b[0, 1] - clip_b[cleaned_count - 1, 1]) <= epsilon
                    ):
                        cleaned_count -= 1

                    changed = True
                    while changed and cleaned_count >= 3:
                        changed = False
                        output_count = 0
                        for index in range(cleaned_count):
                            previous_index = (index - 1 + cleaned_count) % cleaned_count
                            following_index = (index + 1) % cleaned_count
                            twice_area = (
                                (clip_b[index, 0] - clip_b[previous_index, 0])
                                * (clip_b[following_index, 1] - clip_b[index, 1])
                                - (clip_b[index, 1] - clip_b[previous_index, 1])
                                * (clip_b[following_index, 0] - clip_b[index, 0])
                            )
                            if ti.abs(twice_area) <= epsilon:
                                changed = True
                            else:
                                clip_a[output_count, 0] = clip_b[index, 0]
                                clip_a[output_count, 1] = clip_b[index, 1]
                                output_count += 1
                        cleaned_count = output_count
                        for index in range(output_count):
                            clip_b[index, 0] = clip_a[index, 0]
                            clip_b[index, 1] = clip_a[index, 1]

                    if cleaned_count >= 3:
                        signed_area = 0.0
                        for index in range(cleaned_count):
                            following_index = (index + 1) % cleaned_count
                            signed_area += (
                                clip_b[index, 0] * clip_b[following_index, 1]
                                - clip_b[following_index, 0] * clip_b[index, 1]
                            )
                        if not ti.abs(signed_area) > epsilon:
                            cleaned_count = 0
                    else:
                        cleaned_count = 0

                    screen_counts[row] = cleaned_count
                    for index in range(cleaned_count):
                        screen_points[row, index, 0] = clip_b[index, 0]
                        screen_points[row, index, 1] = clip_b[index, 1]
                    statuses[row] = 1


@ti.kernel
def sweep_candidate_batch(
    bounds: ti.types.ndarray(ndim=2),
    sweep_order: ti.types.ndarray(dtype=ti.i32, ndim=1),
    active: ti.types.ndarray(dtype=ti.i32, ndim=1),
    pairs: ti.types.ndarray(dtype=ti.i32, ndim=2),
    result: ti.types.ndarray(dtype=ti.i32, ndim=1),
):
    active_count = 0
    pair_count = 0
    x_active_count = 0
    overflow = 0

    ti.loop_config(serialize=True)
    for order_index in range(sweep_order.shape[0]):
        current = sweep_order[order_index]
        retained = 0
        for active_index in range(active_count):
            other = active[active_index]
            if bounds[other, 2] >= bounds[current, 0]:
                active[retained] = other
                retained += 1
                x_active_count += 1
        active_count = retained

        for active_index in range(active_count):
            other = active[active_index]
            if not (bounds[other, 3] < bounds[current, 1] or bounds[current, 3] < bounds[other, 1]):
                if pair_count >= pairs.shape[0]:
                    overflow = 1
                else:
                    first = ti.min(other, current)
                    second = ti.max(other, current)
                    pairs[pair_count, 0] = first
                    pairs[pair_count, 1] = second
                    pair_count += 1
        active[active_count] = current
        active_count += 1

    result[0] = pair_count
    result[1] = x_active_count
    result[2] = overflow
