"""
DcgRenderPipeline

Pure-Julia port of the CPU render pipeline's numeric stages (projection and clipping,
broad phase, exact overlap tests, topological ordering, styled-edge ownership and
line occlusion). It has no dependencies beyond the Julia standard library: Python
passes NumPy buffers through JuliaCall, which arrive here as zero-copy array views.

Python (`Animation/draw_in_window_3d_framework`) is the reference implementation.
Arithmetic keeps Python's operation order so discrete outputs match exactly.
"""
module DcgRenderPipeline

using Base.Threads

export Workspace, render_frame!, counter_names, timing_names, pysum,
    FRAME_LENGTH, PKT_I_COLUMNS, PKT_F_COLUMNS

include("common.jl")
include("workspace.jl")
include("clipping.jl")
include("projection.jl")
include("broadphase.jl")
include("exact.jl")
include("ordering.jl")
include("occlusion.jl")
include("pipeline.jl")

end # module
