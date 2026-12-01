# Stage 4: topological ordering (scene.OverlapDepthSorter.order_entries) and draw-order assembly.

# Heap order matches the reference key (-average_depth, stable_index, index): deeper first,
# ties by packet index. Keys are unique, so the pop order is independent of heap layout.
@inline heap_before(depth::Vector{Float64}, a::Int32, b::Int32) =
    depth[a] > depth[b] || (depth[a] == depth[b] && a < b)

function heap_push!(heap::Vector{Int32}, depth::Vector{Float64}, value::Int32)
    push!(heap, value)
    i = length(heap)
    while i > 1
        parent = i >> 1
        heap_before(depth, heap[i], heap[parent]) || break
        heap[i], heap[parent] = heap[parent], heap[i]
        i = parent
    end
    return nothing
end

function heap_pop!(heap::Vector{Int32}, depth::Vector{Float64})
    top = heap[1]
    last = pop!(heap)
    n = length(heap)
    if n > 0
        heap[1] = last
        i = 1
        while true
            left = 2 * i
            left > n && break
            child = left
            right = left + 1
            if right <= n && heap_before(depth, heap[right], heap[left])
                child = right
            end
            heap_before(depth, heap[child], heap[i]) || break
            heap[i], heap[child] = heap[child], heap[i]
            i = child
        end
    end
    return top
end

@inline function packet_flag(pkt_i, p::Int, flag::Int32)
    return (Int(pkt_i[p, PI_FLAGS]) & Int(flag)) != 0
end

function ordering_stage!(ws::Workspace, pkt_i)
    t0 = time_ns()
    p_count = ws.packet_count
    fit!(ws.indegree, p_count); fill!(ws.indegree, 0)
    fit!(ws.succ_start, p_count + 1); fill!(ws.succ_start, 0)
    fit!(ws.succ_fill, p_count + 1)

    accepted = 0
    for k in 1:length(ws.edge_far)
        far = ws.edge_far[k]
        far == 0 && continue
        ws.succ_start[far] += 1
        ws.indegree[ws.edge_near[k]] += 1
        accepted += 1
    end
    total = Int32(0)
    for p in 1:p_count
        count = ws.succ_start[p]
        ws.succ_start[p] = total
        total += count
    end
    ws.succ_start[p_count + 1] = total
    copyto!(ws.succ_fill, ws.succ_start)
    fit!(ws.succ, Int(total))
    for k in 1:length(ws.edge_far)
        far = ws.edge_far[k]
        far == 0 && continue
        ws.succ_fill[far] += 1
        ws.succ[ws.succ_fill[far]] = ws.edge_near[k]
    end

    heap = empty!(ws.heap)
    sort_count = 0
    for p in 1:p_count
        ws.in_sort[p] || continue
        sort_count += 1
        ws.indegree[p] == 0 && heap_push!(heap, ws.depth, Int32(p))
    end
    sorted = empty!(ws.sorted)
    while !isempty(heap)
        index = heap_pop!(heap, ws.depth)
        push!(sorted, index)
        for s in (ws.succ_start[index] + 1):ws.succ_start[index + 1]
            successor = ws.succ[s]
            ws.indegree[successor] -= 1
            ws.indegree[successor] == 0 && heap_push!(heap, ws.depth, successor)
        end
    end

    cycle = length(sorted) != sort_count
    if cycle
        # AverageDepthSorter fallback: (-average_depth, stable_index) over every sort entry.
        empty!(sorted)
        for p in 1:p_count
            ws.in_sort[p] && push!(sorted, Int32(p))
        end
        depth = ws.depth
        sort!(sorted; lt = (a, b) -> heap_before(depth, a, b))
    end

    # Draw order: utility underlay (sorted), utility-layer lines, then everything else (sorted).
    order = empty!(ws.order)
    flags = empty!(ws.order_underlay)
    for p in sorted
        if packet_flag(pkt_i, Int(p), FLAG_UNDERLAY)
            push!(order, p - Int32(1)); push!(flags, Int8(1))
        end
    end
    for p in 1:p_count
        if ws.status[p] == STATUS_OK && Int32(pkt_i[p, PI_KIND]) == KIND_LINE && packet_flag(pkt_i, p, FLAG_UTILITY_LINE)
            push!(order, Int32(p - 1)); push!(flags, Int8(0))
        end
    end
    for p in sorted
        if !packet_flag(pkt_i, Int(p), FLAG_UNDERLAY)
            push!(order, p - Int32(1)); push!(flags, Int8(0))
        end
    end

    ws.counters[COUNTER_INDEX["accepted_edge_count"]] = accepted
    ws.counters[COUNTER_INDEX["cycle_detected"]] = cycle ? 1 : 0
    ws.counters[COUNTER_INDEX["projected_count"]] = sort_count
    ws.timings[TIMING_INDEX["ordering_ns"]] = time_ns() - t0
    return nothing
end
