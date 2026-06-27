import numpy
import scipy.signal
import scipy.ndimage


class MiuraMatch ():
    """Finger vein matching: match ratio via cross-correlation

    The method is based on "cross-correlation" between a model and a probe image.
    It convolves the binary image(s) representing the model with the binary image
    representing the probe (rotated by 180 degrees), and evaluates how they
    cross-correlate. If the model and probe are very similar, the output of the
    correlation corresponds to a single scalar and approaches a maximum. The
    value is then normalized by the sum of the pixels lit in both binary images.
    Therefore, the output of this method is a floating-point number in the range
    :math:`[0, 0.5]`. The higher, the better match.

    In case model and probe represent images from the same vein structure, but
    are misaligned, the output is not guaranteed to be accurate. To mitigate this
    aspect, Miura et al. proposed to add a *small* cropping factor to the model
    image, assuming not much information is available on the borders (``ch``, for
    the vertical direction and ``cw``, for the horizontal direction). This allows
    the convolution to yield searches for different areas in the probe image. The
    maximum value is then taken from the resulting operation. The convolution
    result is normalized by the pixels lit in both the cropped model image and
    the matching pixels on the probe that yield the maximum on the resulting
    convolution.

    For this to work properly, input images are supposed to be binary in nature,
    with zeros and ones.

    Based on N. Miura, A. Nagasaka, and T. Miyatake. Feature extraction of finger
    vein patterns based on repeated line tracking and its application to personal
    identification. Machine Vision and Applications, Vol. 15, Num. 4, pp.
    194--203, 2004

    Parameters:

    ch (:py:class:`int`, optional): Maximum search displacement in y-direction.

    cw (:py:class:`int`, optional): Maximum search displacement in x-direction.

    dilation (:py:class:`int`, optional): Tolerance radius in pixels. Before
      correlating, both binary templates are dilated by this radius (a
      ``(2*dilation+1)`` box), so veins that are misregistered by up to
      ``dilation`` pixels still overlap and count as a match. ``0`` (default)
      reproduces the exact original behaviour. Dilating both sides keeps the
      score in :math:`[0, 0.5]` since the normalising pixel sums grow too.

    """

    def __init__(self,
      ch = 80,        # Maximum search displacement in y-direction
      cw = 90,        # Maximum search displacement in x-direction
      dilation = 0,   # Tolerance radius in pixels (0 = exact, original behaviour)
      rot_max = 0,    # Rotation search half-range in degrees (0 = no rotation search)
      rot_step = 2,   # Rotation search step in degrees
      ratio_argmax = False,  # pick the shift with the best NORMALISED ratio, not raw overlap
      edge_inset = 0.0,      # zero the top/bottom edge-rail bands (fraction of finger height)
      ):

        self.ch = ch
        self.cw = cw
        self.dilation = dilation
        self.rot_max = rot_max
        self.rot_step = rot_step
        self.ratio_argmax = ratio_argmax
        self.edge_inset = edge_inset

    def _inset(self, b):
        """Zero the finger-edge RAIL bands: the top and bottom `edge_inset` fraction of
        the template's occupied height. The bright finger-boundary edges every finger
        shares are non-discriminative — they give impostors spurious overlap — so cutting
        them forces the score onto the distinctive interior veins. 0 = keep everything."""
        if self.edge_inset <= 0:
            return b
        rows = numpy.where((b > 0).any(1))[0]
        if rows.size == 0:
            return b
        top, bot = int(rows.min()), int(rows.max())
        m = int(round((bot - top) * self.edge_inset))
        out = b.copy()
        out[:top + m] = 0
        out[bot - m + 1:] = 0
        return out

    def _dilate(self, b):
        """Thicken a binary template by self.dilation px (box footprint)."""
        if self.dilation <= 0:
            return b
        r = int(self.dilation)
        footprint = numpy.ones((2 * r + 1, 2 * r + 1), dtype=bool)
        return scipy.ndimage.binary_dilation(b > 0, structure=footprint).astype(numpy.float64)

    def _window_sums(self, I, out_shape, H, W):
        """Sum of `I` over every H x W window, returned as an array aligned with the
        'valid' correlation output (the window at output position (t,s) is
        I[t:t+H, s:s+W]). Computed with one integral image so it stays O(area)
        instead of O(area * search_window)."""
        P = numpy.zeros((I.shape[0] + 1, I.shape[1] + 1))
        P[1:, 1:] = I.cumsum(0).cumsum(1)
        TT, SS = out_shape
        return (P[H:H+TT, W:W+SS] - P[0:TT, W:W+SS]
                - P[H:H+TT, 0:SS] + P[0:TT, 0:SS])

    def _rotate(self, b, deg):
        """Rotate a binary template about its centre by `deg` degrees (nearest-
        neighbour, same shape). Residual finger tilt that Huang under-corrects is a
        few degrees; the rotation search below tries several angles and keeps the best."""
        if deg == 0:
            return b
        return scipy.ndimage.rotate(b, deg, reshape=False, order=0, mode="constant", cval=0.0)


    def enroll(self, enroll_features):
        """Enrolls the model by computing an average graph for each model"""

        # return the generated model
        return numpy.array(enroll_features)



    def score(self, model, probe):
        """Match `probe` against `model`, returning (score, t0, s0).

        When rot_max > 0, run the translation match over a set of probe rotations
        (-rot_max..+rot_max in rot_step degrees) and keep the best — this absorbs the
        few-degree residual tilt the translation-only match cannot. rot_max == 0
        (default) reduces to the plain translation match below.
        """
        if self.rot_max <= 0:
            return self._score_translation(model, probe)
        best = (-1.0, 0, 0)
        for deg in numpy.arange(-self.rot_max, self.rot_max + 1e-9, self.rot_step):
            s, t0, s0 = self._score_translation(model, self._rotate(probe, float(deg)))
            if s > best[0]:
                best = (s, t0, s0)
        return best

    def _score_translation(self, model, probe):
        """Translation (+dilation) match — the original Miura cross-correlation.

        Parameters:

          model (numpy.ndarray): The model of the user to test the probe agains

          probe (numpy.ndarray): The probe to test


        Returns:

          float: Value between 0 and 0.5, larger value means a better match

        """

        I=probe.astype(numpy.float64)
        I=self._dilate(self._inset(I))   # drop edge rails, then tolerance band (both no-ops at defaults)

        if len(model.shape) == 2:
          model = numpy.array([model])

        scores = []

        # iterate over all models for a given individual
        for md in model:

          # erode model by (ch, cw)
          R = self._dilate(self._inset(md.astype(numpy.float64)))
          h, w = R.shape #same as I
          crop_R = R[self.ch:h-self.ch, self.cw:w-self.cw]

          # correlates using scipy - fastest option available iff the self.ch and
          # self.cw are height (>30). In this case, the number of components
          # returned by the convolution is high and using an FFT-based method
          # yields best results. Otherwise, you may try  the other options bellow
          # -> check our test_correlation() method on the test units for more
          # details and benchmarks.
          Nm = scipy.signal.fftconvolve(I, numpy.rot90(crop_R, k=2), 'valid')
          # 2nd best: use convolve2d or correlate2d directly;
          # Nm = scipy.signal.convolve2d(I, numpy.rot90(crop_R, k=2), 'valid')
          # 3rd best: use correlate2d
          # Nm = scipy.signal.correlate2d(I, crop_R, 'valid')

          cr = crop_R.sum()
          if self.ratio_argmax:
            # Pick the shift with the best NORMALISED ratio, not the most raw
            # overlap. Raw-argmax can park the model on a DENSE patch of the probe
            # where coincidental overlaps are high but the per-window pixel count is
            # large, crushing the ratio. Normalising every candidate shift by its own
            # probe-window pixel count (via an integral image) and taking the max ratio
            # avoids that. Reduces to the same value at the chosen shift either way.
            win = self._window_sums(I, Nm.shape, h - 2*self.ch, w - 2*self.cw)
            ratio = Nm / (cr + win)
            t0, s0 = numpy.unravel_index(ratio.argmax(), ratio.shape)
            scores.append(ratio[t0, s0])
          else:
            # figures out where the maximum is on the resulting matrix
            t0, s0 = numpy.unravel_index(Nm.argmax(), Nm.shape)

            # this is our output
            Nmm = Nm[t0,s0]

            # normalizes the output by the number of pixels lit on the input
            # matrices, taking into consideration the surface that produced the
            # result (i.e., the eroded model and part of the probe)
            scores.append(Nmm/(cr + I[t0:t0+h-2*self.ch, s0:s0+w-2*self.cw].sum()))

        return numpy.mean(scores), t0, s0