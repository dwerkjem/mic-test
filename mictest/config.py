"""Tunable constants and the read-aloud script."""

RATE = 48000

# Take structure: settle | silence | reading | tail
LAUNCH_SETTLE = 1.0  # discarded; absorbs the spread in per-device stream start
QUIET_SECONDS = 2.0  # silent lead-in, used to measure the noise floor
TAIL_SECONDS = 0.5  # slack at the end so the last word isn't clipped
DEFAULT_SPEAK_SECONDS = 15.0  # --timed mode only; self-paced takes as long as it takes
MAX_SPEAK_SECONDS = 300.0  # hard cap on a self-paced take, so ffmpeg gets a -t
CLIP_LEAD_IN = 0.75  # seconds of room tone kept at the head of each blind clip

# Splicing a self-paced take: each line's audio is cut out and joined up, so the
# pauses where you were reading ahead or pressing Enter don't reach the clip.
SPLICE_GUARD = 0.15  # trimmed from each end of a segment, to drop the Enter keystroke
SPLICE_MIN_SEGMENT = 0.25  # below this, keep the raw span rather than trim it to nothing
SPLICE_FADE_MS = 10.0  # ramp at each join, so segments don't butt together with a click

# Levels
TARGET_RMS_DBFS = -20.0  # where loudness matching lands every blind clip
TARGET_PEAK_DBFS = -9.0  # speech peaks here leave headroom without hugging 0
PEAK_CEILING = 0.97

# Analysis
FFT_SIZE = 4096
HUM_DECIMATION = 8  # 48 kHz -> 6 kHz, for fine resolution down at mains frequency
HUM_TARGETS = (50.0, 60.0, 100.0, 120.0)  # mains frequencies and their 2nd harmonics
HUM_WARN_DB = 12.0  # above this much hum over the noise floor, say something

# Each entry is (section, what to perform, what it exercises). Singing is a real
# test of its own: sustained notes expose pitch stability, harmonic richness and
# headroom that clipped speech consonants never show.
READ_SCRIPT = [
    ("Speech", "The quick brown fox jumps over the lazy dog.", "range"),
    ("Speech", "Peter Piper picked a peck of pickled peppers.", "plosives"),
    ("Speech", "She sells seashells by the sea shore.", "sibilance"),
    ("Speech", "How now, brown cow? Round the rugged rock.", "low end"),
    ("Speech", "And now, quietly — testing, one, two, three.", "soft passage"),
    ("Singing", "Hum one steady note, mouth closed. Hold it.", "pitch, low end"),
    ("Singing", "Open up to 'aah', then slide low to high.", "response evenness"),
    ("Singing", "Sing a line you know well, at full voice.", "headroom, sibilance"),
    ("Singing", "The same line again, as quietly as you can.", "noise floor"),
]
