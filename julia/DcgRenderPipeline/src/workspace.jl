# Persistent per-renderer buffers. Everything is reused across frames; nothing here is
# thread-owned. Parallel stages index `chunks` by chunk id, never by thread id.

mutable struct ChunkBuf
    near::Poly3
    pa::Poly2
    pb::Poly2
    ia::Poly2
    ib::Poly2
    sx::Vector{Float64}
    sy::Vector{Float64}
    seg::Vector{Float64}
    seg_src::Vector{Int32}
    lseg::Vector{Float64}
    params::Vector{Float64}
    cands::Vector{Int32}
    culled::Int
    clipped::Int
end

ChunkBuf() = ChunkBuf(
    Poly3(), Poly2(), Poly2(), Poly2(), Poly2(),
    Float64[], Float64[], Float64[], Int32[], Float64[], Float64[], Int32[], 0, 0,
)

const COUNTER_NAMES = (
    "packet_count", "culled_count", "clipped_count", "projected_count", "polygon_count",
    "possible_pair_count", "x_active_pair_count", "bounds_pair_count", "exact_test_count",
    "accepted_edge_count", "cycle_detected", "edge_segment_count", "edge_line_count",
    "line_segment_count", "thread_count", "chunk_count",
)
const TIMING_NAMES = (
    "projection_ns", "merge_ns", "broad_phase_ns", "exact_tests_ns", "ordering_ns",
    "line_occlusion_ns", "edge_ownership_ns", "total_ns",
)
const COUNTER_INDEX = Dict(name => i for (i, name) in enumerate(COUNTER_NAMES))
const TIMING_INDEX = Dict(name => i for (i, name) in enumerate(TIMING_NAMES))

const STATUS_NONE = Int8(0)
const STATUS_OK = Int8(1)
const STATUS_CULLED = Int8(2)
const STATUS_CLIPPED = Int8(3)

mutable struct Workspace
    chunks::Vector{ChunkBuf}
    chunk_ids::Vector{Int}            # chunk id of every packet range, for the merge step
    packet_count::Int
    # Per packet (1-based packet index; offsets stored in these arrays are 0-based counts).
    status::Vector{Int8}
    depth::Vector{Float64}
    scr_start::Vector{Int32}
    scr_count::Vector{Int32}
    eseg_start::Vector{Int32}
    eseg_count::Vector{Int32}
    lseg_start::Vector{Int32}
    lseg_count::Vector{Int32}
    bminx::Vector{Float64}
    bmaxx::Vector{Float64}
    bminy::Vector{Float64}
    bmaxy::Vector{Float64}
    pvalid::Vector{Bool}
    pox::Vector{Float64}
    poy::Vector{Float64}
    poz::Vector{Float64}
    pnx::Vector{Float64}
    pny::Vector{Float64}
    pnz::Vector{Float64}
    in_sort::Vector{Bool}
    # Per vertex row: raw camera points (clipped endpoints for lines).
    cam_x::Vector{Float64}
    cam_y::Vector{Float64}
    cam_z::Vector{Float64}
    # Flat outputs.
    sx::Vector{Float64}
    sy::Vector{Float64}
    eseg::Vector{Float64}
    eseg_src::Vector{Int32}
    eseg_draw::Vector{Int8}
    lseg::Vector{Float64}
    # Broad phase and exact tests.
    poly_idx::Vector{Int32}
    sweep_order::Vector{Int32}
    active::Vector{Int32}
    pair_a::Vector{Int32}
    pair_b::Vector{Int32}
    edge_far::Vector{Int32}
    edge_near::Vector{Int32}
    # Ordering.
    indegree::Vector{Int32}
    succ_start::Vector{Int32}
    succ_fill::Vector{Int32}
    succ::Vector{Int32}
    heap::Vector{Int32}
    sorted::Vector{Int32}
    # Emission.
    order::Vector{Int32}              # 0-based packet indices in draw order
    order_underlay::Vector{Int8}
    occluders::Vector{Int32}
    lines::Vector{Int32}
    owner::Vector{Int32}
    counters::Vector{Int64}
    timings::Vector{Float64}
end

function Workspace()
    return Workspace(
        ChunkBuf[], Int[], 0,
        Int8[], Float64[], Int32[], Int32[], Int32[], Int32[], Int32[], Int32[],
        Float64[], Float64[], Float64[], Float64[],
        Bool[], Float64[], Float64[], Float64[], Float64[], Float64[], Float64[], Bool[],
        Float64[], Float64[], Float64[],
        Float64[], Float64[], Float64[], Int32[], Int8[], Float64[],
        Int32[], Int32[], Int32[], Int32[], Int32[], Int32[], Int32[],
        Int32[], Int32[], Int32[], Int32[], Int32[], Int32[],
        Int32[], Int8[], Int32[], Int32[], Int32[],
        zeros(Int64, length(COUNTER_NAMES)), zeros(Float64, length(TIMING_NAMES)),
    )
end

counter_names() = collect(COUNTER_NAMES)
timing_names() = collect(TIMING_NAMES)

# Resize without losing capacity; contents are undefined after growth.
@inline function fit!(v::Vector, n::Int)
    length(v) != n && resize!(v, n)
    return v
end

function ensure_chunks!(ws::Workspace, count::Int)
    while length(ws.chunks) < count
        push!(ws.chunks, ChunkBuf())
    end
    return ws
end
