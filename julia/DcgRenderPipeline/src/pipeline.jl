# Single entry point called once per frame from Python.

"""
    render_frame!(ws, frame, pkt_i, pkt_f, verts, edges, pre_screen, key_count)

Run projection, broad phase, exact tests, ordering, line occlusion and styled-edge ownership
for one frame. All inputs are NumPy buffers (zero-copy through JuliaCall):

- `frame`      Float64[FRAME_LENGTH]
- `pkt_i`      Int32[P, PKT_I_COLUMNS]  kind, flags, vertex/edge/screen offsets and counts (0-based offsets)
- `pkt_f`      Float64[P, PKT_F_COLUMNS] normal xyz, horizontal plane, pre-projected depth
- `verts`      Float64[V, 3] world points (camera points for pre-projected polygons)
- `edges`      Int32[E, 3]  face-edge slot a, slot b, interned key id (0-based)
- `pre_screen` Float64[S, 2] screen points of pre-projected packets

Results stay in `ws`; read them before the next call.
"""
function render_frame!(ws::Workspace, frame::AbstractVector{Float64}, pkt_i, pkt_f, verts, edges,
                       pre_screen, key_count::Integer)
    t0 = time_ns()
    fp = FrameParams(frame)
    p_count = size(pkt_i, 1)
    ws.packet_count = p_count
    fill!(ws.counters, 0)
    ws.counters[COUNTER_INDEX["packet_count"]] = p_count
    ws.counters[COUNTER_INDEX["thread_count"]] = nthreads()

    for field in (:status, :depth, :scr_start, :scr_count, :eseg_start, :eseg_count, :lseg_start,
                  :lseg_count, :bminx, :bmaxx, :bminy, :bmaxy, :pvalid, :pox, :poy, :poz, :pnx,
                  :pny, :pnz, :in_sort)
        fit!(getfield(ws, field), p_count)
    end
    v_count = size(verts, 1)
    fit!(ws.cam_x, v_count); fit!(ws.cam_y, v_count); fit!(ws.cam_z, v_count)

    project_stage!(ws, fp, pkt_i, pkt_f, verts, edges, pre_screen)
    broad_phase_stage!(ws, fp, pkt_i, pkt_f)
    exact_stage!(ws, fp)
    ordering_stage!(ws, pkt_i)
    occlusion_stage!(ws, fp, pkt_i)
    ownership_stage!(ws, edges, Int(key_count))
    ws.timings[TIMING_INDEX["total_ns"]] = time_ns() - t0
    return ws
end
