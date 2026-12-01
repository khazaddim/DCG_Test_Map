# Shared constants, frame parameters, buffers and CPython-compatible summation.

# Packet kinds (column 1 of the integer packet table).
const KIND_SKIP = Int32(0)         # handled entirely by Python (streams and other non-entries)
const KIND_POLYGON = Int32(1)      # polygon projected here
const KIND_LINE = Int32(2)         # world line projected here
const KIND_PRE_POLYGON = Int32(3)  # polygon already projected by Python (images, billboards)
const KIND_PRE_OTHER = Int32(4)    # non-polygon entry already projected by Python (text)

# Packet flags (column 2).
const FLAG_CULL = Int32(1)         # back-face cull with the packet normal
const FLAG_OCCLUDER = Int32(2)     # polygon occludes lines
const FLAG_UNDERLAY = Int32(4)     # drawn before everything else (utility underlay)
const FLAG_UTILITY_LINE = Int32(8) # utility-layer line, never sorted or occluded
const FLAG_HPLANE = Int32(16)      # horizontal_plane column is valid

# Integer packet table columns (0-based starts into the buffers, row-major (P, 10)).
const PI_KIND = 1
const PI_FLAGS = 2
const PI_VSTART = 3
const PI_VCOUNT = 4
const PI_ESTART = 5
const PI_ECOUNT = 6
const PI_SSTART = 7
const PI_SCOUNT = 8
const PI_CSTART = 9
const PI_CCOUNT = 10
const PKT_I_COLUMNS = 10

# Float packet table columns (row-major (P, 5)).
const PF_NX = 1
const PF_NY = 2
const PF_NZ = 3
const PF_HPLANE = 4
const PF_DEPTH = 5
const PKT_F_COLUMNS = 5

# Frame vector layout (Python fills it with the exact values the reference renderer uses,
# including trig results, so Julia never recomputes them).
const FRAME_LENGTH = 22

struct FrameParams
    width::Float64
    height::Float64
    center_x::Float64
    center_y::Float64
    focal::Float64
    distance::Float64
    near::Float64
    target_x::Float64
    target_y::Float64
    target_z::Float64
    cos_yaw::Float64
    sin_yaw::Float64
    cos_pitch::Float64
    sin_pitch::Float64
    eye_x::Float64
    eye_y::Float64
    eye_z::Float64
    area_epsilon::Float64
    depth_epsilon::Float64       # sorter depth epsilon
    line_depth_epsilon::Float64  # renderer depth epsilon used by line occlusion
    use_sweep::Bool
    use_coplanar::Bool
end

function FrameParams(v::AbstractVector{Float64})
    length(v) == FRAME_LENGTH || throw(ArgumentError("frame vector must have $FRAME_LENGTH entries"))
    return FrameParams(
        v[1], v[2], v[3], v[4], v[5], v[6], v[7], v[8], v[9], v[10], v[11], v[12],
        v[13], v[14], v[15], v[16], v[17], v[18], v[19], v[20], v[21] != 0.0, v[22] != 0.0,
    )
end

# CPython 3.12+ sums floats with Neumaier compensation. The reference renderer uses
# sum() for centroids, areas and average depths, so mirror it to keep results identical.
# Usage: s, c = pysum_init(x0); s, c = pysum_add(s, c, x); ...; pysum_finish(s, c).
# The first item is added to the int 0 start value, which is exact except for -0.0 -> 0.0.
@inline pysum_init(x::Float64) = (0.0 + x, 0.0)

@inline function pysum_add(s::Float64, c::Float64, x::Float64)
    t = s + x
    if abs(s) >= abs(x)
        c += (s - t) + x
    else
        c += (x - t) + s
    end
    return t, c
end

@inline pysum_finish(s::Float64, c::Float64) = (c != 0.0 && isfinite(c)) ? s + c : s

# sum() of an empty sequence is the int 0; callers treat that as 0.0.
function pysum(values::AbstractVector{Float64}, n::Int = length(values))
    n == 0 && return 0.0
    s, c = pysum_init(values[1])
    for i in 2:n
        s, c = pysum_add(s, c, values[i])
    end
    return pysum_finish(s, c)
end

# Python's min(1.0, max(0.0, x)) with Python's tie and ordering behaviour.
@inline clamp01(x::Float64) = (m = x > 0.0 ? x : 0.0; m < 1.0 ? m : 1.0)

# Growable polygon buffers. Capacity survives empty!, so steady-state frames do not allocate.
mutable struct Poly2
    x::Vector{Float64}
    y::Vector{Float64}
end
Poly2() = Poly2(Float64[], Float64[])
@inline Base.length(p::Poly2) = length(p.x)
@inline Base.isempty(p::Poly2) = isempty(p.x)
@inline clear!(p::Poly2) = (empty!(p.x); empty!(p.y); p)
@inline function add!(p::Poly2, x::Float64, y::Float64)
    push!(p.x, x)
    push!(p.y, y)
    return p
end
@inline droplast!(p::Poly2) = (pop!(p.x); pop!(p.y); p)

mutable struct Poly3
    x::Vector{Float64}
    y::Vector{Float64}
    z::Vector{Float64}
end
Poly3() = Poly3(Float64[], Float64[], Float64[])
@inline Base.length(p::Poly3) = length(p.x)
@inline clear!(p::Poly3) = (empty!(p.x); empty!(p.y); empty!(p.z); p)
@inline function add!(p::Poly3, x::Float64, y::Float64, z::Float64)
    push!(p.x, x)
    push!(p.y, y)
    push!(p.z, z)
    return p
end

# Deterministic static partition of 1:n into `chunks` contiguous ranges. Output never
# depends on thread scheduling because every chunk owns a fixed index range.
@inline chunk_range(c::Int, chunks::Int, n::Int) = ((c - 1) * n ÷ chunks + 1):(c * n ÷ chunks)
@inline chunk_count(n::Int) = n == 0 ? 0 : min(n, 4 * nthreads())
