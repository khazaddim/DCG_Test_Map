# Stage 5: line occlusion (CpuRenderer3D._visible_line_segments) and styled-edge ownership.

@inline function point_on_segment(px, py, sx, sy, ex, ey, epsilon)
    cross = (px - sx) * (ey - sy) - (py - sy) * (ex - sx)
    abs(cross) > epsilon && return false
    dot = ((px - sx) * (ex - sx)) + ((py - sy) * (ey - sy))
    dot < -epsilon && return false
    dx = ex - sx
    dy = ey - sy
    squared_length = (dx * dx) + (dy * dy)
    return dot <= squared_length + epsilon
end

function point_in_polygon(ws::Workspace, px::Float64, py::Float64, p::Int, epsilon::Float64)
    s0 = Int(ws.scr_start[p]); n = Int(ws.scr_count[p])
    inside = false
    for i in 1:n
        nxt = i == n ? 1 : i + 1
        sx = ws.sx[s0 + i]; sy = ws.sy[s0 + i]
        ex = ws.sx[s0 + nxt]; ey = ws.sy[s0 + nxt]
        point_on_segment(px, py, sx, sy, ex, ey, epsilon) && return true
        (sy > py) != (ey > py) || continue
        denominator = ey - sy
        abs(denominator) <= epsilon && continue
        boundary_x = sx + (py - sy) * (ex - sx) / denominator
        if boundary_x >= px - epsilon
            inside = !inside
        end
    end
    return inside
end

# renderer._segment_intersection_parameter. Returns (found, parameter).
@inline function segment_parameter(ls_x, ls_y, le_x, le_y, es_x, es_y, ee_x, ee_y)
    epsilon = 1e-7
    line_dx = le_x - ls_x
    line_dy = le_y - ls_y
    edge_dx = ee_x - es_x
    edge_dy = ee_y - es_y
    denominator = line_dx * edge_dy - line_dy * edge_dx
    abs(denominator) <= epsilon && return (false, 0.0)
    offset_x = es_x - ls_x
    offset_y = es_y - ls_y
    line_amount = (offset_x * edge_dy - offset_y * edge_dx) / denominator
    edge_amount = (offset_x * line_dy - offset_y * line_dx) / denominator
    if -epsilon <= line_amount && line_amount <= 1.0 + epsilon &&
       -epsilon <= edge_amount && edge_amount <= 1.0 + epsilon
        return (true, clamp01(line_amount))
    end
    return (false, 0.0)
end

# renderer._line_depth_at_screen_point. Returns (ok, depth).
function line_depth_at(fp::FrameParams, mx::Float64, my::Float64,
                       sx::Float64, sy::Float64, sz::Float64, ex::Float64, ey::Float64, ez::Float64)
    normalized_x = (mx - fp.center_x) / fp.focal
    normalized_y = (my - fp.center_y) / fp.focal
    delta_x = ex - sx
    delta_y = ey - sy
    delta_z = ez - sz
    have_x = false; have_y = false
    amount_x = 0.0; amount_y = 0.0; weight_x = 0.0; weight_y = 0.0
    x_denominator = normalized_x * delta_z - delta_x
    if abs(x_denominator) > 1e-9
        have_x = true
        weight_x = abs(x_denominator)
        amount_x = (sx - normalized_x * sz) / x_denominator
    end
    y_denominator = normalized_y * delta_z - delta_y
    if abs(y_denominator) > 1e-9
        have_y = true
        weight_y = abs(y_denominator)
        amount_y = (sy - normalized_y * sz) / y_denominator
    end
    if !have_x && !have_y
        depth = 0.5 * (sz + ez)
        return depth >= fp.near ? (true, depth) : (false, 0.0)
    end
    # max(candidates, key=weight) keeps the first candidate on ties.
    amount = (have_x && have_y) ? (weight_y > weight_x ? amount_y : amount_x) : (have_x ? amount_x : amount_y)
    amount = clamp01(amount)
    depth = sz + delta_z * amount
    return depth >= fp.near ? (true, depth) : (false, 0.0)
end

@inline lerp(a::Float64, b::Float64, amount::Float64) = a + (b - a) * amount

function visible_line_segments!(ws::Workspace, cb::ChunkBuf, fp::FrameParams, p::Int, v0::Int)
    s0 = Int(ws.scr_start[p])
    lx0 = ws.sx[s0 + 1]; ly0 = ws.sy[s0 + 1]
    lx1 = ws.sx[s0 + 2]; ly1 = ws.sy[s0 + 2]
    lminx = lx1 < lx0 ? lx1 : lx0
    lminy = ly1 < ly0 ? ly1 : ly0
    lmaxx = lx1 > lx0 ? lx1 : lx0
    lmaxy = ly1 > ly0 ? ly1 : ly0

    params = empty!(cb.params)
    push!(params, 0.0); push!(params, 1.0)
    cands = empty!(cb.cands)
    for o32 in ws.occluders
        o = Int(o32)
        (lmaxx < ws.bminx[o] || lminx > ws.bmaxx[o] || lmaxy < ws.bminy[o] || lminy > ws.bmaxy[o]) && continue
        push!(cands, o32)
        os0 = Int(ws.scr_start[o]); on = Int(ws.scr_count[o])
        for i in 1:on
            nxt = i == on ? 1 : i + 1
            found, parameter = segment_parameter(
                lx0, ly0, lx1, ly1, ws.sx[os0 + i], ws.sy[os0 + i], ws.sx[os0 + nxt], ws.sy[os0 + nxt],
            )
            found && push!(params, parameter)
        end
    end

    if isempty(cands)
        push_line_segment!(cb, lx0, ly0, lx1, ly1)
        return nothing
    end

    sort!(params)
    unique_count = 0
    for r in 1:length(params)
        value = params[r]
        if unique_count == 0 || abs(value - params[unique_count]) > 1e-6
            unique_count += 1
            params[unique_count] = value
        end
    end
    cx0 = ws.cam_x[v0 + 1]; cy0 = ws.cam_y[v0 + 1]; cz0 = ws.cam_z[v0 + 1]
    cx1 = ws.cam_x[v0 + 2]; cy1 = ws.cam_y[v0 + 2]; cz1 = ws.cam_z[v0 + 2]
    for r in 1:(unique_count - 1)
        start_amount = params[r]
        end_amount = params[r + 1]
        end_amount - start_amount <= 1e-6 && continue
        amount = 0.5 * (start_amount + end_amount)
        mx = lerp(lx0, lx1, amount)
        my = lerp(ly0, ly1, amount)
        ok, line_depth = line_depth_at(fp, mx, my, cx0, cy0, cz0, cx1, cy1, cz1)
        ok || continue
        occluded = false
        for c32 in cands
            c = Int(c32)
            point_in_polygon(ws, mx, my, c, 1e-6) || continue
            ok_depth, polygon_depth = ray_plane_depth(ws, fp, c, mx, my)
            ok_depth || continue
            if line_depth > polygon_depth + fp.line_depth_epsilon
                occluded = true
                break
            end
        end
        occluded && continue
        push_line_segment!(
            cb,
            lerp(lx0, lx1, start_amount), lerp(ly0, ly1, start_amount),
            lerp(lx0, lx1, end_amount), lerp(ly0, ly1, end_amount),
        )
    end
    return nothing
end

@inline function push_line_segment!(cb::ChunkBuf, x0, y0, x1, y1)
    push!(cb.lseg, x0); push!(cb.lseg, y0); push!(cb.lseg, x1); push!(cb.lseg, y1)
    return nothing
end

function occlusion_chunk!(ws::Workspace, cb::ChunkBuf, fp::FrameParams, lines::Vector{Int32},
                          lrange::UnitRange{Int}, pkt_i)
    empty!(cb.lseg)
    for r in lrange
        p = Int(lines[r])
        ws.lseg_start[p] = length(cb.lseg) ÷ 4
        before = length(cb.lseg)
        if packet_flag(pkt_i, p, FLAG_UTILITY_LINE)
            s0 = Int(ws.scr_start[p])
            push_line_segment!(cb, ws.sx[s0 + 1], ws.sy[s0 + 1], ws.sx[s0 + 2], ws.sy[s0 + 2])
        else
            visible_line_segments!(ws, cb, fp, p, Int(pkt_i[p, PI_VSTART]))
        end
        ws.lseg_count[p] = (length(cb.lseg) - before) ÷ 4
    end
    return nothing
end

function occlusion_stage!(ws::Workspace, fp::FrameParams, pkt_i)
    t0 = time_ns()
    p_count = ws.packet_count
    fill!(ws.lseg_start, 0); fill!(ws.lseg_count, 0)

    # Occluders are the drawn (non-underlay) polygons that block lines.
    occluders = empty!(ws.occluders)
    lines = empty!(ws.lines)
    for p in 1:p_count
        ws.status[p] == STATUS_OK || continue
        kind = Int32(pkt_i[p, PI_KIND])
        if kind == KIND_LINE
            push!(lines, Int32(p))
        elseif is_polygon_kind(kind) && ws.scr_count[p] >= 3 && ws.in_sort[p] &&
               packet_flag(pkt_i, p, FLAG_OCCLUDER) && !packet_flag(pkt_i, p, FLAG_UNDERLAY)
            push!(occluders, Int32(p))
        end
    end

    chunks = chunk_count(length(lines))
    ensure_chunks!(ws, chunks)
    n_lines = length(lines)
    @threads for c in 1:chunks
        occlusion_chunk!(ws, ws.chunks[c], fp, lines, chunk_range(c, chunks, n_lines), pkt_i)
    end
    total = 0
    for c in 1:chunks
        cb = ws.chunks[c]
        for r in chunk_range(c, chunks, n_lines)
            ws.lseg_start[lines[r]] += Int32(total)
        end
        total += length(cb.lseg) ÷ 4
    end
    fit!(ws.lseg, 4 * total)
    for c in 1:chunks
        cb = ws.chunks[c]
        r = chunk_range(c, chunks, n_lines)
        isempty(r) && continue
        copyto!(ws.lseg, 4 * Int(ws.lseg_start[lines[first(r)]]) + 1, cb.lseg, 1, length(cb.lseg))
    end
    empty!(lines)
    ws.counters[COUNTER_INDEX["line_segment_count"]] = total
    ws.timings[TIMING_INDEX["line_occlusion_ns"]] = time_ns() - t0
    return nothing
end

# The last entry in draw order carrying an edge key owns it; only the owner draws the segment.
function ownership_stage!(ws::Workspace, edges, key_count::Int)
    t0 = time_ns()
    owner = fit!(ws.owner, key_count + 1)
    fill!(owner, 0)
    total = 0
    for (pos, p0) in enumerate(ws.order)
        p = Int(p0) + 1
        start = Int(ws.eseg_start[p])
        for s in 1:Int(ws.eseg_count[p])
            owner[Int(edges[Int(ws.eseg_src[start + s]) + 1, 3]) + 1] = pos
        end
        total += Int(ws.eseg_count[p])
    end
    drawn = 0
    for (pos, p0) in enumerate(ws.order)
        p = Int(p0) + 1
        start = Int(ws.eseg_start[p])
        for s in 1:Int(ws.eseg_count[p])
            key = Int(edges[Int(ws.eseg_src[start + s]) + 1, 3]) + 1
            draw = owner[key] == pos
            ws.eseg_draw[start + s] = draw ? Int8(1) : Int8(0)
            drawn += draw
        end
    end
    ws.counters[COUNTER_INDEX["edge_segment_count"]] = total
    ws.counters[COUNTER_INDEX["edge_line_count"]] = drawn
    ws.timings[TIMING_INDEX["edge_ownership_ns"]] = time_ns() - t0
    return nothing
end
