package fcsim.forge;

import java.util.Random;

/**
 * Deterministic, fast xoshiro256** PRNG extending {@link Random} with exact {@link #copy()} state cloning.
 * Used for per-seat CRN streams and exact RNG state cloning at Branch-at-Draw counterfactual forks.
 */
final class CloneableRandom extends Random {
    private static final long serialVersionUID = 1L;

    private long s0;
    private long s1;
    private long s2;
    private long s3;

    CloneableRandom(long seed) {
        super(0L);
        initFromSeed(seed);
    }

    private CloneableRandom(long s0, long s1, long s2, long s3) {
        super(0L);
        this.s0 = s0;
        this.s1 = s1;
        this.s2 = s2;
        this.s3 = s3;
    }

    private void initFromSeed(long seed) {
        long z = seed;
        s0 = mix64(z += 0x9E3779B97F4A7C15L);
        s1 = mix64(z += 0x9E3779B97F4A7C15L);
        s2 = mix64(z += 0x9E3779B97F4A7C15L);
        s3 = mix64(z + 0x9E3779B97F4A7C15L);
        if ((s0 | s1 | s2 | s3) == 0L) {
            s0 = 0x9E3779B97F4A7C15L;
        }
    }

    @Override
    public synchronized void setSeed(long seed) {
        // Note: super(0L) invokes setSeed before subclass constructor completes; initFromSeed handles it cleanly.
        initFromSeed(seed);
    }

    /** Exact state snapshot: the clone produces the identical future sequence of random numbers. */
    CloneableRandom copy() {
        return new CloneableRandom(s0, s1, s2, s3);
    }

    private long nextWord() {
        final long result = Long.rotateLeft(s1 * 5L, 7) * 9L;
        final long t = s1 << 17;
        s2 ^= s0;
        s3 ^= s1;
        s1 ^= s2;
        s0 ^= s3;
        s2 ^= t;
        s3 = Long.rotateLeft(s3, 45);
        return result;
    }

    @Override
    protected int next(int bits) {
        return (int) (nextWord() >>> (64 - bits));
    }

    @Override
    public long nextLong() {
        return nextWord();
    }

    static long mix64(long z) {
        z = (z ^ (z >>> 30)) * 0xBF58476D1CE4E5B9L;
        z = (z ^ (z >>> 27)) * 0x94D049BB133111EBL;
        return z ^ (z >>> 31);
    }

    static long deriveSeed(long baseSeed, long salt) {
        return mix64(baseSeed ^ mix64(salt));
    }
}
