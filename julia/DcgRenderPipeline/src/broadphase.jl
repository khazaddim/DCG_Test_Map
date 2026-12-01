# Stage 2: screen bounds and camera-space planes per polygon, then candidate pairs.

@inline is_polygon_kind(kind::Int32) = kind == KIND_POLYGON || kind == KIND_PRE_POLYGON

# scene._plane_from_camera_points over every raw camera point of the packet.
function compute_plane!(ws::Workspace, p::Int, v0::Int, vn::Int)
    vn < 3 && return false
    ox = ws.cam_x[v0 + 1]; oy = ws.cam_y[v0 + 1]; oz = ws.cam_z[v0 + 1]
    for j in 2:(vn - 1)
        ax = ws.cam_x[v0 + j] - ox; ay = ws.cam_y[v0 + j] - oy; az = ws.cam_z[v0 + j] - oz
        for k in (j + 1):vn
            bx = ws.cam_x[v0 + k] - ox; by = ws.cam_y[v0 + k] - oy; bz = ws.cam_z[v0 + k] - oz
            nx = ay * bz - az * by
            ny = az * bx - ax * bz
            nz = ax * by - ay * bx
            if (nx * nx + ny * ny + nz * nz) > 1e-12
                ws.pox[p] = ox; ws.poy[p] = oy; ws.poz[p] = oz
                ws.pnx[p] = nx; ws.pny[p] = ny; ws.pnz[p] = nz
                return true
            end
        end
    end
    return false
end

# Per-packet preparation for sort entries: membership, bounds and the sorter's ray-plane.
function prepare_chunk!(ws::Workspace, prange::UnitRange{Int}, pkt_i)
    sx = ws.sx; sy = ws.sy
    for p in prange
        kind = Int32(pkt_i[p, PI_KIND])
        ok = ws.status[p] == STATUS_OK
        utility_line = kind == KIND_LINE && (Int(pkt_i[p, PI_FLAGS]) & Int(FLAG_UTILITY_LINE)) != 0
        ws.in_sort[p] = ok && !utility_line
        ws.pvalid[p] = false
        if !(ok && is_polygon_kind(kind)) || ws.scr_count[p] < 3
            continue
        end
        s0 = Int(ws.scr_start[p]); n = Int(ws.scr_count[p])
        mnx = sx[s0 + 1]; mxx = mnx; mny = sy[s0 + 1]; mxy = mny
        for i in 2:n
            x = sx[s0 + i]; y = sy[s0 + i]
            x < mnx && (mnx = x)
            x > mxx && (mxx = x)
            y < mny && (mny = y)
            y > mxy && (mxy = y)
        end
        ws.bminx[p] = mnx; ws.bmaxx[p] = mxx; ws.bminy[p] = mny; ws.bmaxy[p] = mxy
        ws.pvalid[p] = compute_plane!(ws, p, Int(pkt_i[p, PI_VSTART]), Int(pkt_i[p, PI_VCOUNT]))
    end
    return nothing
end

@inline function bounds_overlap(ws::Workspace, first::Int, second::Int)
    (ws.bmaxx[first] < ws.bminx[second] || ws.bmaxx[second] < ws.bminx[first]) && return false
    (ws.bmaxy[first] < ws.bminy[second] || ws.bmaxy[second] < ws.bminy[first]) && return false
    return true
end

@inline function sweep_before(ws::Workspace, a::Int32, b::Int32)
    ax = ws.bminx[a]; bx = ws.bminx[b]
    return ax < bx || (ax == bx && a < b)
end

# scene._sweep_candidate_pairs. The active list keeps insertion order, so pairs come out
# in the same order as the Python reference.
function sweep_pairs!(ws::Workspace)
    order = copy!(fit!(ws.sweep_order, length(ws.poly_idx)), ws.poly_idx)
    sort!(order; lt = (a, b) -> sweep_before(ws, a, b))
    active = empty!(ws.active)
    x_active = 0
    for cur32 in order
        cur = Int(cur32)
        min_x = ws.bminx[cur]
        kept = 0
        for r in 1:length(active)
            other = active[r]
            if ws.bmaxx[other] >= min_x
                kept += 1
                active[kept] = other
            end
        end
        resize!(active, kept)
        x_active += kept
        for r in 1:kept
            other = Int(active[r])
            bounds_overlap(ws, cur, other) || continue
            push!(ws.pair_a, Int32(min(other, cur)))
            push!(ws.pair_b, Int32(max(other, cur)))
        end
        push!(active, cur32)
    end
    return x_active
end

# scene._all_pairs_candidate_pairs
function all_pairs!(ws::Workspace)
    n = length(ws.poly_idx)
    for i in 1:n, j in (i + 1):n
        push!(ws.pair_a, ws.poly_idx[i])
        push!(ws.pair_b, ws.poly_idx[j])
    end
    return n * (n - 1) ÷ 2
end

@inline same_point(ax, ay, bx, by) = ax == bx && ay == by

# True when `edge` (a_i -> a_next, as stored in polygon `a`) is the same undirected edge as one of `b`'s.
function shares_edge(ws::Workspace, b::Int, ex0, ey0, ex1, ey1)
    nb = Int(ws.scr_count[b]); s0 = Int(ws.scr_start[b])
    for j in 1:nb
        x0 = ws.sx[s0 + j]; y0 = ws.sy[s0 + j]
        nxt = j == nb ? 1 : j + 1
        x1 = ws.sx[s0 + nxt]; y1 = ws.sy[s0 + nxt]
        same_point(x0, y0, x1, y1) && continue
        if (same_point(ex0, ey0, x0, y0) && same_point(ex1, ey1, x1, y1)) ||
           (same_point(ex0, ey0, x1, y1) && same_point(ex1, ey1, x0, y0))
            return true
        end
    end
    return false
end

@inline function axis_range(ws::Workspace, p::Int, ax::Float64, ay::Float64)
    s0 = Int(ws.scr_start[p]); n = Int(ws.scr_count[p])
    v = ws.sx[s0 + 1] * ax + ws.sy[s0 + 1] * ay
    mn = v; mx = v
    for i in 2:n
        v = ws.sx[s0 + i] * ax + ws.sy[s0 + i] * ay
        v < mn && (mn = v)
        v > mx && (mx = v)
    end
    return mn, mx
end

# scene._filter_coplanar_edge_pairs for one pair: true when the pair is dropped. Duplicated
# edges use the orientation of their last occurrence, matching the reference's dict overwrite.
function coplanar_drop(ws::Workspace, a::Int, b::Int)
    na = Int(ws.scr_count[a]); s0 = Int(ws.scr_start[a])
    for i in 1:na
        nxt = i == na ? 1 : i + 1
        x0 = ws.sx[s0 + i]; y0 = ws.sy[s0 + i]
        x1 = ws.sx[s0 + nxt]; y1 = ws.sy[s0 + nxt]
        same_point(x0, y0, x1, y1) && continue
        later_duplicate = false
        for j in (i + 1):na
            jn = j == na ? 1 : j + 1
            u0 = ws.sx[s0 + j]; v0 = ws.sy[s0 + j]
            u1 = ws.sx[s0 + jn]; v1 = ws.sy[s0 + jn]
            same_point(u0, v0, u1, v1) && continue
            if (same_point(x0, y0, u0, v0) && same_point(x1, y1, u1, v1)) ||
               (same_point(x0, y0, u1, v1) && same_point(x1, y1, u0, v0))
                later_duplicate = true
                break
            end
        end
        later_duplicate && continue
        shares_edge(ws, b, x0, y0, x1, y1) || continue
        axis_x = y0 - y1
        axis_y = x1 - x0
        first_min, first_max = axis_range(ws, a, axis_x, axis_y)
        second_min, second_max = axis_range(ws, b, axis_x, axis_y)
        if first_max < second_min + 1e-7 || second_max < first_min + 1e-7
            return true
        end
    end
    return false
end

function filter_coplanar!(ws::Workspace, pkt_i, pkt_f)
    kept = 0
    for k in 1:length(ws.pair_a)
        a = Int(ws.pair_a[k]); b = Int(ws.pair_b[k])
        drop = (Int(pkt_i[a, PI_FLAGS]) & Int(FLAG_HPLANE)) != 0 &&
               (Int(pkt_i[b, PI_FLAGS]) & Int(FLAG_HPLANE)) != 0 &&
               pkt_f[a, PF_HPLANE] == pkt_f[b, PF_HPLANE] &&
               coplanar_drop(ws, a, b)
        if !drop
            kept += 1
            ws.pair_a[kept] = ws.pair_a[k]
            ws.pair_b[kept] = ws.pair_b[k]
        end
    end
    resize!(ws.pair_a, kept)
    resize!(ws.pair_b, kept)
    return nothing
end

function broad_phase_stage!(ws::Workspace, fp::FrameParams, pkt_i, pkt_f)
    p_count = ws.packet_count
    t0 = time_ns()
    fit!(ws.in_sort, p_count)
    chunks = chunk_count(p_count)
    @threads for c in 1:chunks
        prepare_chunk!(ws, chunk_range(c, chunks, p_count), pkt_i)
    end
    empty!(ws.poly_idx)
    for p in 1:p_count
        if ws.status[p] == STATUS_OK && is_polygon_kind(Int32(pkt_i[p, PI_KIND])) && ws.scr_count[p] >= 3
            push!(ws.poly_idx, Int32(p))
        end
    end
    empty!(ws.pair_a); empty!(ws.pair_b)
    x_active = fp.use_sweep ? sweep_pairs!(ws) : all_pairs!(ws)
    bounds_pairs = length(ws.pair_a)
    fp.use_coplanar && filter_coplanar!(ws, pkt_i, pkt_f)
    npoly = length(ws.poly_idx)
    ws.counters[COUNTER_INDEX["polygon_count"]] = npoly
    ws.counters[COUNTER_INDEX["possible_pair_count"]] = npoly * (npoly - 1) ÷ 2
    ws.counters[COUNTER_INDEX["x_active_pair_count"]] = x_active
    ws.counters[COUNTER_INDEX["bounds_pair_count"]] = bounds_pairs
    ws.counters[COUNTER_INDEX["exact_test_count"]] = length(ws.pair_a)
    ws.timings[TIMING_INDEX["broad_phase_ns"]] = time_ns() - t0
    return nothing
end
