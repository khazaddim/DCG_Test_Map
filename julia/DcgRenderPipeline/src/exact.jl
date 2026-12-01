# Stage 3: exact overlap tests. Ports scene.overlapping_polygon_depths and its helpers.

@inline function polygon_axis_range(sx, sy, s0::Int, n::Int, ax::Float64, ay::Float64)
    v = sx[s0 + 1] * ax + sy[s0 + 1] * ay
    mn = v; mx = v
    for i in 2:n
        v = sx[s0 + i] * ax + sy[s0 + i] * ay
        v < mn && (mn = v)
        v > mx && (mx = v)
    end
    return mn, mx
end

# scene.convex_screen_polygons_overlap (separating axis test, epsilon 1e-7).
function screen_polygons_overlap(sx, sy, a0::Int, an::Int, b0::Int, bn::Int)
    (an < 3 || bn < 3) && return false
    for side in 1:2
        p0 = side == 1 ? a0 : b0
        pn = side == 1 ? an : bn
        for i in 1:pn
            nxt = i == pn ? 1 : i + 1
            ex = sx[p0 + nxt] - sx[p0 + i]
            ey = sy[p0 + nxt] - sy[p0 + i]
            ax = -ey
            ay = ex
            first_min, first_max = polygon_axis_range(sx, sy, a0, an, ax, ay)
            second_min, second_max = polygon_axis_range(sx, sy, b0, bn, ax, ay)
            if first_max < second_min + 1e-7 || second_max < first_min + 1e-7
                return false
            end
        end
    end
    return true
end

# scene._signed_polygon_area over a Poly2 or a slice of the flat screen arrays.
@inline function signed_area(xs, ys, s0::Int, n::Int)
    s, c = pysum_init(xs[s0 + 1] * ys[s0 + 2] - ys[s0 + 1] * xs[s0 + 2])
    for i in 2:n
        nxt = i == n ? 1 : i + 1
        s, c = pysum_add(s, c, xs[s0 + i] * ys[s0 + nxt] - ys[s0 + i] * xs[s0 + nxt])
    end
    return 0.5 * pysum_finish(s, c)
end

# scene._convex_polygon_intersection (Sutherland-Hodgman against a convex clip polygon).
# Subject and clip are slices of the flat screen arrays; the result is returned in one of
# the two scratch polygons.
function convex_intersection!(a::Poly2, b::Poly2, sx, sy, subj0::Int, subjn::Int, clip0::Int, clipn::Int)
    orientation = signed_area(sx, sy, clip0, clipn) >= 0.0 ? 1.0 : -1.0
    cur = clear!(a)
    for i in 1:subjn
        add!(cur, sx[subj0 + i], sy[subj0 + i])
    end
    other = b
    for clip_index in 1:clipn
        isempty(cur) && return cur
        cs_x = sx[clip0 + clip_index]; cs_y = sy[clip0 + clip_index]
        nxt = clip_index == clipn ? 1 : clip_index + 1
        ce_x = sx[clip0 + nxt]; ce_y = sy[clip0 + nxt]
        edge_x = ce_x - cs_x
        edge_y = ce_y - cs_y
        clear!(other)
        n = length(cur)
        px = cur.x[n]; py = cur.y[n]
        previous_inside = orientation * (edge_x * (py - cs_y) - edge_y * (px - cs_x)) >= -1e-7
        for i in 1:n
            x = cur.x[i]; y = cur.y[i]
            current_inside = orientation * (edge_x * (y - cs_y) - edge_y * (x - cs_x)) >= -1e-7
            if current_inside != previous_inside
                # scene._line_intersection(previous, current, clip_start, clip_end)
                seg_x = x - px
                seg_y = y - py
                denominator = seg_x * edge_y - seg_y * edge_x
                if abs(denominator) <= 1e-12
                    add!(other, x, y)
                else
                    off_x = cs_x - px
                    off_y = cs_y - py
                    amount = (off_x * edge_y - off_y * edge_x) / denominator
                    add!(other, px + amount * seg_x, py + amount * seg_y)
                end
            end
            current_inside && add!(other, x, y)
            px = x; py = y
            previous_inside = current_inside
        end
        cur, other = other, cur
    end
    return cur
end

# scene.ray_plane_depth against a precomputed plane. Returns (ok, depth).
@inline function ray_plane_depth(ws::Workspace, fp::FrameParams, p::Int, sx::Float64, sy::Float64)
    ws.pvalid[p] || return (false, 0.0)
    ray_x = (sx - fp.center_x) / fp.focal
    ray_y = (sy - fp.center_y) / fp.focal
    denominator = ws.pnx[p] * ray_x + ws.pny[p] * ray_y + ws.pnz[p] * 1.0
    abs(denominator) <= 1e-12 && return (false, 0.0)
    depth = (ws.pnx[p] * ws.pox[p] + ws.pny[p] * ws.poy[p] + ws.pnz[p] * ws.poz[p]) / denominator
    return depth >= fp.near ? (true, depth) : (false, 0.0)
end

# One candidate pair. Returns (farther, nearer) as 1-based packet indices, or (0, 0) for no edge.
function exact_pair(ws::Workspace, cb::ChunkBuf, fp::FrameParams, first::Int, second::Int)
    a0 = Int(ws.scr_start[first]); an = Int(ws.scr_count[first])
    b0 = Int(ws.scr_start[second]); bn = Int(ws.scr_count[second])
    screen_polygons_overlap(ws.sx, ws.sy, a0, an, b0, bn) || return (0, 0)
    overlap = convex_intersection!(cb.ia, cb.ib, ws.sx, ws.sy, a0, an, b0, bn)
    n = length(overlap)
    n < 3 && return (0, 0)
    abs(signed_area(overlap.x, overlap.y, 0, n)) <= fp.area_epsilon && return (0, 0)
    sx, cx = pysum_init(overlap.x[1])
    sy, cy = pysum_init(overlap.y[1])
    for i in 2:n
        sx, cx = pysum_add(sx, cx, overlap.x[i])
        sy, cy = pysum_add(sy, cy, overlap.y[i])
    end
    sample_x = pysum_finish(sx, cx) / n
    sample_y = pysum_finish(sy, cy) / n
    ok_a, depth_a = ray_plane_depth(ws, fp, first, sample_x, sample_y)
    ok_a || return (0, 0)
    ok_b, depth_b = ray_plane_depth(ws, fp, second, sample_x, sample_y)
    ok_b || return (0, 0)
    abs(depth_a - depth_b) <= fp.depth_epsilon && return (0, 0)
    return depth_a > depth_b ? (first, second) : (second, first)
end

function exact_stage!(ws::Workspace, fp::FrameParams)
    t0 = time_ns()
    n = length(ws.pair_a)
    fit!(ws.edge_far, n); fit!(ws.edge_near, n)
    chunks = chunk_count(n)
    ensure_chunks!(ws, chunks)
    @threads for c in 1:chunks
        cb = ws.chunks[c]
        for k in chunk_range(c, chunks, n)
            far, near = exact_pair(ws, cb, fp, Int(ws.pair_a[k]), Int(ws.pair_b[k]))
            ws.edge_far[k] = Int32(far)
            ws.edge_near[k] = Int32(near)
        end
    end
    ws.timings[TIMING_INDEX["exact_tests_ns"]] = time_ns() - t0
    return nothing
end
