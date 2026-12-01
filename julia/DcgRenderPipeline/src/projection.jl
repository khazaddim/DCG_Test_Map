# Stage 1: per-packet projection, run in deterministic chunks of packets.

@inline function column_pysum(verts, v0::Int, n::Int, col::Int)
    s, c = pysum_init(Float64(verts[v0 + 1, col]))
    for k in 2:n
        s, c = pysum_add(s, c, Float64(verts[v0 + k, col]))
    end
    return pysum_finish(s, c)
end

# CpuRenderer3D._is_face_visible
function face_visible(fp::FrameParams, verts, v0::Int, n::Int, nx::Float64, ny::Float64, nz::Float64)
    n == 0 && return true
    count = Float64(n)
    cx = column_pysum(verts, v0, n, 1) / count
    cy = column_pysum(verts, v0, n, 2) / count
    cz = column_pysum(verts, v0, n, 3) / count
    ex = fp.eye_x - cx
    ey = fp.eye_y - cy
    ez = fp.eye_z - cz
    return (nx * ex + ny * ey + nz * ez) > 1e-6
end

# CpuRenderer3D._project_face_edges: project the face's original edges, never the clipped outline.
function project_face_edges!(cb::ChunkBuf, ws::Workspace, fp::FrameParams, edges, estart::Int, ecount::Int, v0::Int)
    cam_x = ws.cam_x; cam_y = ws.cam_y; cam_z = ws.cam_z
    for e in 1:ecount
        row = estart + e
        ia = v0 + Int(edges[row, 1]) + 1
        ib = v0 + Int(edges[row, 2]) + 1
        ok, x0, y0, z0, x1, y1, z1 = clip_line_near(
            cam_x[ia], cam_y[ia], cam_z[ia], cam_x[ib], cam_y[ib], cam_z[ib], fp.near,
        )
        ok || continue
        s0x, s0y = camera_to_screen(fp, x0, y0, z0)
        s1x, s1y = camera_to_screen(fp, x1, y1, z1)
        ok, a, b, c, d = clip_line_viewport(s0x, s0y, s1x, s1y, fp.width, fp.height)
        ok || continue
        push!(cb.seg, a); push!(cb.seg, b); push!(cb.seg, c); push!(cb.seg, d)
        push!(cb.seg_src, Int32(row - 1))
    end
    return nothing
end

function project_polygon_packet!(cb::ChunkBuf, ws::Workspace, fp::FrameParams, p::Int, flags::Int,
                                 v0::Int, n::Int, estart::Int, ecount::Int, nx, ny, nz, verts, edges)
    if (flags & Int(FLAG_CULL)) != 0 && !face_visible(fp, verts, v0, n, nx, ny, nz)
        ws.status[p] = STATUS_CULLED
        cb.culled += 1
        return nothing
    end
    cam_x = ws.cam_x; cam_y = ws.cam_y; cam_z = ws.cam_z
    for k in 1:n
        x, y, z = world_to_camera(fp, Float64(verts[v0 + k, 1]), Float64(verts[v0 + k, 2]), Float64(verts[v0 + k, 3]))
        cam_x[v0 + k] = x; cam_y[v0 + k] = y; cam_z[v0 + k] = z
    end

    clip_polygon_near!(cb.near, cam_x, cam_y, cam_z, v0, n, fp.near)
    nc = length(cb.near)
    if nc < 3
        ws.status[p] = STATUS_CLIPPED
        cb.clipped += 1
        return nothing
    end
    a = clear!(cb.pa)
    for i in 1:nc
        sx, sy = camera_to_screen(fp, cb.near.x[i], cb.near.y[i], cb.near.z[i])
        add!(a, sx, sy)
    end
    clip_polygon_viewport!(a, cb.pb, fp.width, fp.height)
    cleaned = clean_polygon!(a, cb.pb, 1e-5)
    if length(cleaned) < 3
        ws.status[p] = STATUS_CLIPPED
        cb.clipped += 1
        return nothing
    end
    s, c = pysum_init(cb.near.z[1])
    for i in 2:nc
        s, c = pysum_add(s, c, cb.near.z[i])
    end
    ws.depth[p] = pysum_finish(s, c) / nc
    append!(cb.sx, cleaned.x)
    append!(cb.sy, cleaned.y)
    ws.scr_count[p] = length(cleaned)
    ws.status[p] = STATUS_OK
    if ecount > 0
        before = length(cb.seg_src)
        project_face_edges!(cb, ws, fp, edges, estart, ecount, v0)
        ws.eseg_count[p] = length(cb.seg_src) - before
    end
    return nothing
end

function project_line_packet!(cb::ChunkBuf, ws::Workspace, fp::FrameParams, p::Int, v0::Int, n::Int, verts)
    if n != 2
        ws.status[p] = STATUS_CLIPPED
        cb.clipped += 1
        return nothing
    end
    x0, y0, z0 = world_to_camera(fp, Float64(verts[v0 + 1, 1]), Float64(verts[v0 + 1, 2]), Float64(verts[v0 + 1, 3]))
    x1, y1, z1 = world_to_camera(fp, Float64(verts[v0 + 2, 1]), Float64(verts[v0 + 2, 2]), Float64(verts[v0 + 2, 3]))
    ok, cx0, cy0, cz0, cx1, cy1, cz1 = clip_line_near(x0, y0, z0, x1, y1, z1, fp.near)
    if !ok
        ws.status[p] = STATUS_CLIPPED
        cb.clipped += 1
        return nothing
    end
    s0x, s0y = camera_to_screen(fp, cx0, cy0, cz0)
    s1x, s1y = camera_to_screen(fp, cx1, cy1, cz1)
    ok, a, b, c, d = clip_line_viewport(s0x, s0y, s1x, s1y, fp.width, fp.height)
    if !ok
        ws.status[p] = STATUS_CLIPPED
        cb.clipped += 1
        return nothing
    end
    ws.cam_x[v0 + 1] = cx0; ws.cam_y[v0 + 1] = cy0; ws.cam_z[v0 + 1] = cz0
    ws.cam_x[v0 + 2] = cx1; ws.cam_y[v0 + 2] = cy1; ws.cam_z[v0 + 2] = cz1
    s, cc = pysum_init(cz0)
    s, cc = pysum_add(s, cc, cz1)
    ws.depth[p] = pysum_finish(s, cc) / 2
    push!(cb.sx, a); push!(cb.sy, b)
    push!(cb.sx, c); push!(cb.sy, d)
    ws.scr_count[p] = 2
    ws.status[p] = STATUS_OK
    return nothing
end

function project_chunk!(ws::Workspace, cb::ChunkBuf, fp::FrameParams, prange::UnitRange{Int},
                        pkt_i, pkt_f, verts, edges, pre_screen)
    empty!(cb.sx); empty!(cb.sy); empty!(cb.seg); empty!(cb.seg_src)
    cb.culled = 0
    cb.clipped = 0
    for p in prange
        kind = Int32(pkt_i[p, PI_KIND])
        flags = Int(pkt_i[p, PI_FLAGS])
        v0 = Int(pkt_i[p, PI_VSTART]); n = Int(pkt_i[p, PI_VCOUNT])
        estart = Int(pkt_i[p, PI_ESTART]); ecount = Int(pkt_i[p, PI_ECOUNT])
        ws.status[p] = STATUS_NONE
        ws.depth[p] = 0.0
        ws.scr_start[p] = length(cb.sx)
        ws.scr_count[p] = 0
        ws.eseg_start[p] = length(cb.seg_src)
        ws.eseg_count[p] = 0
        if kind == KIND_POLYGON
            project_polygon_packet!(
                cb, ws, fp, p, flags, v0, n, estart, ecount,
                Float64(pkt_f[p, PF_NX]), Float64(pkt_f[p, PF_NY]), Float64(pkt_f[p, PF_NZ]), verts, edges,
            )
        elseif kind == KIND_LINE
            project_line_packet!(cb, ws, fp, p, v0, n, verts)
        elseif kind == KIND_PRE_POLYGON || kind == KIND_PRE_OTHER
            s0 = Int(pkt_i[p, PI_SSTART]); sn = Int(pkt_i[p, PI_SCOUNT])
            for k in 1:sn
                push!(cb.sx, Float64(pre_screen[s0 + k, 1]))
                push!(cb.sy, Float64(pre_screen[s0 + k, 2]))
            end
            ws.scr_count[p] = sn
            ws.depth[p] = Float64(pkt_f[p, PF_DEPTH])
            ws.status[p] = STATUS_OK
            if kind == KIND_PRE_POLYGON
                # Python supplies raw camera points for these packets in place of world points.
                for k in 1:n
                    ws.cam_x[v0 + k] = Float64(verts[v0 + k, 1])
                    ws.cam_y[v0 + k] = Float64(verts[v0 + k, 2])
                    ws.cam_z[v0 + k] = Float64(verts[v0 + k, 3])
                end
                if ecount > 0
                    before = length(cb.seg_src)
                    project_face_edges!(cb, ws, fp, edges, estart, ecount, v0)
                    ws.eseg_count[p] = length(cb.seg_src) - before
                end
            end
        end
    end
    return nothing
end

# Stage 1 driver plus the ordered merge of chunk buffers into flat arrays.
function project_stage!(ws::Workspace, fp::FrameParams, pkt_i, pkt_f, verts, edges, pre_screen)
    p_count = ws.packet_count
    chunks = chunk_count(p_count)
    ensure_chunks!(ws, chunks)
    t0 = time_ns()
    @threads for c in 1:chunks
        project_chunk!(ws, ws.chunks[c], fp, chunk_range(c, chunks, p_count), pkt_i, pkt_f, verts, edges, pre_screen)
    end
    t1 = time_ns()

    total_points = 0
    total_segments = 0
    culled = 0
    clipped = 0
    for c in 1:chunks
        cb = ws.chunks[c]
        for p in chunk_range(c, chunks, p_count)
            ws.scr_start[p] += Int32(total_points)
            ws.eseg_start[p] += Int32(total_segments)
        end
        total_points += length(cb.sx)
        total_segments += length(cb.seg_src)
        culled += cb.culled
        clipped += cb.clipped
    end
    fit!(ws.sx, total_points); fit!(ws.sy, total_points)
    fit!(ws.eseg, 4 * total_segments); fit!(ws.eseg_src, total_segments); fit!(ws.eseg_draw, total_segments)
    @threads for c in 1:chunks
        cb = ws.chunks[c]
        r = chunk_range(c, chunks, p_count)
        isempty(r) && continue
        point_base = Int(ws.scr_start[first(r)])
        segment_base = Int(ws.eseg_start[first(r)])
        copyto!(ws.sx, point_base + 1, cb.sx, 1, length(cb.sx))
        copyto!(ws.sy, point_base + 1, cb.sy, 1, length(cb.sy))
        copyto!(ws.eseg, 4 * segment_base + 1, cb.seg, 1, length(cb.seg))
        copyto!(ws.eseg_src, segment_base + 1, cb.seg_src, 1, length(cb.seg_src))
    end
    t2 = time_ns()
    ws.counters[COUNTER_INDEX["culled_count"]] = culled
    ws.counters[COUNTER_INDEX["clipped_count"]] = clipped
    ws.counters[COUNTER_INDEX["chunk_count"]] = chunks
    ws.timings[TIMING_INDEX["projection_ns"]] = t1 - t0
    ws.timings[TIMING_INDEX["merge_ns"]] = t2 - t1
    return nothing
end
