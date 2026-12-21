/// The Output resolution's size, `(width, height)`: 2560 x 1440 as the game ships (`hos_output_size`). Under the
/// stand-in host, the shipped size.
#[must_use]
pub fn output_size() -> (u32, u32) {
    // SAFETY: value calls; the host reads its own settings.
    unsafe { (crate::host::hos_output_size(0), crate::host::hos_output_size(1)) }
}

/// The render targets' GPU pool for this output, from the game's `game` bytes (`hos_rt_pool_size`: the host's
/// policy, scaled with the output's pixels, at least 512 MB, with the sun shadows' room). Under the stand-in host,
/// `game`.
#[must_use]
pub fn rt_pool_size(game: u64) -> u64 {
    // SAFETY: a value call.
    unsafe { crate::host::hos_rt_pool_size(game) }
}

/// (stereo 3D's test harness, HOS_STEREO_EYE) The eye's terms for row 0 of the projection at guest address `projection`
/// (P[0][2], P[0][3]); `None` while the harness is off or for a projection that is not the picture's.
#[must_use]
pub fn stereo_shift(projection: u64) -> Option<[f32; 2]> {
    #[cfg(not(feature = "fake"))]
    {
        let mut out = [0f32; 2];
        // SAFETY: out holds the two floats the host writes.
        (unsafe { crate::ffi::hos_stereo_shift(projection, out.as_mut_ptr()) } != 0).then_some(out)
    }
    #[cfg(feature = "fake")]
    {
        let _ = projection;
        None
    }
}

/// (stereo 3D) The eye distance the game's culling is widened by this frame, in millimetres (the renderer's,
/// gpu/vk/vk_stereo_eyes.cpp `stereo_eyes_cull_mm`): 0 while stereo is off.
#[must_use]
pub fn stereo_cull_mm() -> i32 {
    #[cfg(not(feature = "fake"))]
    {
        // SAFETY: no arguments; the host answers 0 with no renderer.
        unsafe { crate::ffi::rx_stereo_cull_mm() }
    }
    #[cfg(feature = "fake")]
    {
        crate::fake::stereo_cull_mm()
    }
}

/// (stereo 3D) How much of the picture's width the eyes' crop cuts off, in millionths, for the cameras to be opened by (the
/// renderer's, gpu/vk/vk_stereo_eyes.cpp `stereo_eyes_lens_ppm`): 0 for the game's own lens.
#[must_use]
pub fn stereo_lens_ppm() -> i32 {
    #[cfg(not(feature = "fake"))]
    {
        // SAFETY: no arguments; the host answers 0 with no renderer.
        unsafe { crate::ffi::rx_stereo_lens_ppm() }
    }
    #[cfg(feature = "fake")]
    {
        crate::fake::stereo_lens_ppm()
    }
}

/// The temporal upscalers' camera jitter for the projection at guest address `projection` this frame, in clip
/// space; `None` when none is added.
#[must_use]
pub fn jitter_clip(projection: u64) -> Option<[f32; 2]> {
    let mut out = [0f32; 2];
    // SAFETY: out holds the two floats the host writes.
    (unsafe { crate::host::hos_dlss_jitter_clip(projection, out.as_mut_ptr()) } != 0).then_some(out)
}
