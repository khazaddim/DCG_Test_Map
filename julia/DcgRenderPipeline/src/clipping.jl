# Camera transform and clipping. Every function mirrors Animation/draw_in_window_3d_framework/math3d.py
# operation for operation (no fused multiply-add, same comparison directions), so results are bit-identical.

@inline function world_to_camera(fp::FrameParams, x::Float64, y::Float64, z::Float64)
    dx = x - fp.target_x
    dy = y - fp.target_y
    dz = z - fp.target_z
    rotated_x = fp.cos_yaw * dx - fp.sin_yaw * dy
    rotated_y = fp.sin_yaw * dx + fp.cos_yaw * dy
    screen_down = fp.cos_pitch * rotated_y - fp.sin_pitch * dz
    forward_depth = fp.distance - fp.sin_pitch * rotated_y - fp.cos_pitch * dz
    return rotated_x, screen_down, forward_depth
end

@inline function camera_to_screen(fp::FrameParams, x::Float64, y::Float64, z::Float64)
    scale = fp.focal / z
    return fp.center_x + x * scale, fp.center_y + y * scale
end

# clip_polygon_near over camera-space rows v0+1:v0+n of (cx, cy, cz) (v0 is a 0-based row offset).
function clip_polygon_near!(out::Poly3, cx, cy, cz, v0::Int, n::Int, near::Float64)
    clear!(out)
    n == 0 && return out
    last = v0 + n
    px = cx[last]; py = cy[last]; pz = cz[last]
    previous_inside = pz >= near
    for k in 1:n
        i = v0 + k
        x = cx[i]; y = cy[i]; z = cz[i]
        current_inside = z >= near
        if current_inside != previous_inside
            denominator = z - pz
            t = (near - pz) / denominator
            add!(out, px + t * (x - px), py + t * (y - py), near)
        end
        current_inside && add!(out, x, y, z)
        px = x; py = y; pz = z
        previous_inside = current_inside
    end
    return out
end

# clip_line_near. Returns (ok, x0, y0, z0, x1, y1, z1).
@inline function clip_line_near(x0, y0, z0, x1, y1, z1, near::Float64)
    inside_0 = z0 >= near
    inside_1 = z1 >= near
    if !inside_0 && !inside_1
        return (false, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    end
    if inside_0 && inside_1
        return (true, x0, y0, z0, x1, y1, z1)
    end
    t = (near - z0) / (z1 - z0)
    ix = x0 + t * (x1 - x0)
    iy = y0 + t * (y1 - y0)
    if inside_0
        return (true, x0, y0, z0, ix, iy, near)
    end
    return (true, ix, iy, near, x1, y1, z1)
end

# One Sutherland-Hodgman pass of clip_polygon_to_viewport.
function clip_polygon_axis!(out::Poly2, input::Poly2, axis::Int, boundary::Float64, keep_greater::Bool)
    clear!(out)
    n = length(input)
    n == 0 && return out
    ax = input.x; ay = input.y
    px = ax[n]; py = ay[n]
    pa = axis == 1 ? px : py
    previous_inside = keep_greater ? pa >= boundary : pa <= boundary
    for i in 1:n
        x = ax[i]; y = ay[i]
        ca = axis == 1 ? x : y
        current_inside = keep_greater ? ca >= boundary : ca <= boundary
        if current_inside != previous_inside
            delta = ca - pa
            t = (boundary - pa) / delta
            add!(out, px + t * (x - px), py + t * (y - py))
        end
        current_inside && add!(out, x, y)
        px = x; py = y; pa = ca
        previous_inside = current_inside
    end
    return out
end

# clip_polygon_to_viewport. `a` holds the input; `b` is scratch. The result ends up in `a`.
function clip_polygon_viewport!(a::Poly2, b::Poly2, width::Float64, height::Float64)
    clip_polygon_axis!(b, a, 1, 0.0, true)
    clip_polygon_axis!(a, b, 1, width, false)
    clip_polygon_axis!(b, a, 2, 0.0, true)
    clip_polygon_axis!(a, b, 2, height, false)
    return a
end

# clean_polygon. The input in `a` is consumed; `b` is scratch. Returns the buffer holding
# the cleaned polygon (length 0 when the polygon degenerates).
function clean_polygon!(a::Poly2, b::Poly2, epsilon::Float64)
    clear!(b)
    for i in 1:length(a)
        x = a.x[i]; y = a.y[i]
        if isempty(b) || abs(x - b.x[end]) > epsilon || abs(y - b.y[end]) > epsilon
            add!(b, x, y)
        end
    end
    if length(b) >= 2 && abs(b.x[1] - b.x[end]) <= epsilon && abs(b.y[1] - b.y[end]) <= epsilon
        droplast!(b)
    end

    cur = b
    other = a
    changed = true
    while changed && length(cur) >= 3
        changed = false
        clear!(other)
        count = length(cur)
        for index in 1:count
            cx = cur.x[index]; cy = cur.y[index]
            previous = index == 1 ? count : index - 1
            following = index == count ? 1 : index + 1
            twice_area = (cx - cur.x[previous]) * (cur.y[following] - cy) -
                         (cy - cur.y[previous]) * (cur.x[following] - cx)
            if abs(twice_area) <= epsilon
                changed = true
            else
                add!(other, cx, cy)
            end
        end
        cur, other = other, cur
    end

    if length(cur) < 3
        clear!(cur)
        return cur
    end
    n = length(cur)
    s, c = pysum_init(cur.x[1] * cur.y[2] - cur.x[2] * cur.y[1])
    for index in 2:n
        nxt = index == n ? 1 : index + 1
        s, c = pysum_add(s, c, cur.x[index] * cur.y[nxt] - cur.x[nxt] * cur.y[index])
    end
    signed_area = pysum_finish(s, c)
    if !(abs(signed_area) > epsilon)
        clear!(cur)
    end
    return cur
end

# clip_line_to_viewport (Liang-Barsky). Returns (ok, x0, y0, x1, y1).
@inline function clip_line_viewport(x0::Float64, y0::Float64, x1::Float64, y1::Float64,
                                    width::Float64, height::Float64)
    dx = x1 - x0
    dy = y1 - y0
    t_enter = 0.0
    t_leave = 1.0
    for side in 1:4
        if side == 1
            direction = -dx; distance = x0
        elseif side == 2
            direction = dx; distance = width - x0
        elseif side == 3
            direction = -dy; distance = y0
        else
            direction = dy; distance = height - y0
        end
        if abs(direction) < 1e-12
            if distance < 0.0
                return (false, 0.0, 0.0, 0.0, 0.0)
            end
            continue
        end
        ratio = distance / direction
        if direction < 0.0
            t_enter = ratio > t_enter ? ratio : t_enter
        else
            t_leave = ratio < t_leave ? ratio : t_leave
        end
        if t_enter > t_leave
            return (false, 0.0, 0.0, 0.0, 0.0)
        end
    end
    return (true, x0 + t_enter * dx, y0 + t_enter * dy, x0 + t_leave * dx, y0 + t_leave * dy)
end
