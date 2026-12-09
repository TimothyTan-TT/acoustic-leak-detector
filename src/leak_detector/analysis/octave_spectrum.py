import numpy as np


class OctaveSpectrum:
    """Octave-band levels (dB full scale) of a sensor reading, for display."""

    CENTRES_HZ = (125, 250, 500, 1000, 2000, 4000)
    LEAK_BAND_HZ = (500, 2000)

    def levels(self, samples: list[float], sample_rate_hz: int) -> list[float]:
        """Power in each octave band (dB), one value per centre frequency."""
        x = np.asarray(samples, dtype=np.float64)
        if x.size == 0:
            return [-120.0] * len(self.CENTRES_HZ)
        power = np.abs(np.fft.rfft(x - x.mean())) ** 2 / (x.size**2 / 2)
        freqs = np.fft.rfftfreq(x.size, 1.0 / sample_rate_hz)
        levels = []
        for centre in self.CENTRES_HZ:
            band = (freqs >= centre / np.sqrt(2)) & (freqs < centre * np.sqrt(2))
            levels.append(round(float(10 * np.log10(power[band].sum() + 1e-12)), 1))
        return levels
