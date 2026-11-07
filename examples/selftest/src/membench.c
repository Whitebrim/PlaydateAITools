// membench.c -- `call membench`: what memory and code fetches cost on this device.
//
// Logs "membench <test> <ns> ns/<unit>" lines: sequential and random reads of the heap (external
// RAM on the device) and of the update callback's stack, writes, calls into code that does or
// does not fit the instruction cache, and whether a preload of a line overlaps work. docs/hardware.md
// keeps the results.

#include <stdint.h>
#include <stdio.h>

#include "pd_api.h"
#include "pdtools.h"

#define LINE 32  // Cortex-M7 cache line

// PLD on the device; MSVC (the Simulator on Windows) has no __builtin_prefetch.
#if defined(__GNUC__) || defined(__clang__)
#define PRELOAD(address) __builtin_prefetch(address)
#else
#define PRELOAD(address) ((void)(address))
#endif

static PlaydateAPI* pd;
static volatile uint32_t sink;

static float now(void)
{
	return pd->system->getElapsedTime();
}

static void report(const char* test, float seconds, float units, const char* unit)
{
	pdt_log("membench %-22s %8.1f ns/%s", test, (double)(seconds * 1e9f / units), unit);
}

// A random cycle through the cache lines of `words`: each line's first word holds the index of
// the next line's first word.
static void makeChase(uint32_t* words, int bytes)
{
	int lines = bytes / LINE, step = LINE / 4;
	uint32_t seed = 12345;
	for ( int i = 0; i < lines; ++i )
		words[i * step] = (uint32_t)i;
	// Sattolo's shuffle: a single cycle through every line
	for ( int i = lines - 1; i > 0; --i )
	{
		seed = seed * 1664525u + 1013904223u;
		int j = (int)((seed >> 8) % (uint32_t)i);
		uint32_t t = words[i * step];
		words[i * step] = words[j * step];
		words[j * step] = t;
	}
	for ( int i = 0; i < lines; ++i )
		words[i * step] *= (uint32_t)step;
}

static float chase(const uint32_t* words, int steps)
{
	float t0 = now();
	uint32_t i = 0;
	for ( int s = 0; s < steps; ++s )
		i = words[i];
	float t = now() - t0;
	sink = i;
	return t;
}

static float readSequential(const uint32_t* words, int bytes, int reps)
{
	float t0 = now();
	uint32_t sum = 0;
	for ( int r = 0; r < reps; ++r )
		for ( int i = 0; i < bytes / 4; i += 4 )
			sum += words[i] + words[i + 1] + words[i + 2] + words[i + 3];
	float t = now() - t0;
	sink = sum;
	return t;
}

static float writeSequential(uint32_t* words, int bytes, int reps)
{
	float t0 = now();
	for ( int r = 0; r < reps; ++r )
		for ( int i = 0; i < bytes / 4; i += 4 )
		{
			words[i] = (uint32_t)r;
			words[i + 1] = (uint32_t)i;
			words[i + 2] = (uint32_t)r;
			words[i + 3] = (uint32_t)i;
		}
	return now() - t0;
}

// Random lines of `words` (a power of two of them), each read and followed by `work` steps of
// arithmetic; with `ahead`, the line that many reads on is preloaded (__builtin_prefetch: PLD)
// before the read, so that its fetch could run during the work.
static float workLines(const uint32_t* words, uint32_t lines, int steps, int work, int ahead)
{
	const uint32_t step = LINE / 4, mask = lines - 1;
	uint32_t seedRead = 1, seedAhead = 1;
	for ( int i = 0; i < ahead; ++i )
		seedAhead = seedAhead * 1664525u + 1013904223u;
	uint32_t acc = 0;
	float t0 = now();
	for ( int s = 0; s < steps; ++s )
	{
		if ( ahead )
		{
			PRELOAD(&words[((seedAhead >> 10) & mask) * step]);
			seedAhead = seedAhead * 1664525u + 1013904223u;
		}
		acc += words[((seedRead >> 10) & mask) * step];
		seedRead = seedRead * 1664525u + 1013904223u;
		for ( int k = 0; k < work; ++k )
			acc = acc * 69069u + 1u;
	}
	float t = now() - t0;
	sink = acc;
	return t;
}

static void preloadBench(const uint32_t* big, int bigBytes, const uint32_t* small, int smallBytes)
{
	const int steps = 20000;
	char name[40];
	for ( int work = 0; work <= 200; work += 100 )
	{
		snprintf(name, sizeof(name), "work %d, cached", work);
		report(name, workLines(small, (uint32_t)(smallBytes / LINE), steps, work, 0), (float)steps, "step");
		snprintf(name, sizeof(name), "work %d, miss", work);
		report(name, workLines(big, (uint32_t)(bigBytes / LINE), steps, work, 0), (float)steps, "step");
		for ( int ahead = 1; ahead <= 4; ahead *= 2 )
		{
			snprintf(name, sizeof(name), "work %d, miss, preload +%d", work, ahead);
			report(name, workLines(big, (uint32_t)(bigBytes / LINE), steps, work, ahead), (float)steps, "step");
		}
	}
}

#if TARGET_PLAYDATE
// 256 small functions 64 bytes apart: 16 KB of code, four times the Rev A's instruction cache.
#define CODE_FN(a, b) static __attribute__((noinline, aligned(64))) int code_##a##_##b(int x) { return (x ^ (a * 16 + b)) + (x >> 2); }
#define CODE_ROW(a) CODE_FN(a, 0) CODE_FN(a, 1) CODE_FN(a, 2) CODE_FN(a, 3) CODE_FN(a, 4) CODE_FN(a, 5) CODE_FN(a, 6) \
	CODE_FN(a, 7) CODE_FN(a, 8) CODE_FN(a, 9) CODE_FN(a, 10) CODE_FN(a, 11) CODE_FN(a, 12) CODE_FN(a, 13) CODE_FN(a, 14) CODE_FN(a, 15)
CODE_ROW(0) CODE_ROW(1) CODE_ROW(2) CODE_ROW(3) CODE_ROW(4) CODE_ROW(5) CODE_ROW(6) CODE_ROW(7)
CODE_ROW(8) CODE_ROW(9) CODE_ROW(10) CODE_ROW(11) CODE_ROW(12) CODE_ROW(13) CODE_ROW(14) CODE_ROW(15)
#define CODE_PTR(a, b) code_##a##_##b,
#define CODE_PTRS(a) CODE_PTR(a, 0) CODE_PTR(a, 1) CODE_PTR(a, 2) CODE_PTR(a, 3) CODE_PTR(a, 4) CODE_PTR(a, 5) CODE_PTR(a, 6) \
	CODE_PTR(a, 7) CODE_PTR(a, 8) CODE_PTR(a, 9) CODE_PTR(a, 10) CODE_PTR(a, 11) CODE_PTR(a, 12) CODE_PTR(a, 13) CODE_PTR(a, 14) CODE_PTR(a, 15)
static int (*const sCode[256])(int) = {
	CODE_PTRS(0) CODE_PTRS(1) CODE_PTRS(2) CODE_PTRS(3) CODE_PTRS(4) CODE_PTRS(5) CODE_PTRS(6) CODE_PTRS(7)
	CODE_PTRS(8) CODE_PTRS(9) CODE_PTRS(10) CODE_PTRS(11) CODE_PTRS(12) CODE_PTRS(13) CODE_PTRS(14) CODE_PTRS(15)
};

static void codeBench(void)
{
	const int reps = 200;
	int x = 1;
	float t0 = now();
	for ( int r = 0; r < reps; ++r )
		for ( int i = 0; i < 256; ++i )
			x = sCode[i](x);  // every call a different line
	float tMiss = now() - t0;
	t0 = now();
	for ( int r = 0; r < reps; ++r )
		for ( int i = 0; i < 256; ++i )
			x = sCode[i & 15](x);  // 16 functions, 1 KB: always cached
	float tHit = now() - t0;
	sink = (uint32_t)x;
	report("call, cached code", tHit, reps * 256.0f, "call");
	report("call, code miss", tMiss, reps * 256.0f, "call");
}
#endif

#if TARGET_PLAYDATE
// The stack's untouched part: FreeRTOS fills a task's stack with 0xA5 when it creates it. Reads
// the internal RAM below the stack pointer (nothing is written) and lists the runs of that fill.
void membench_stack_room(const char* when)
{
	volatile uint32_t here = 0;
	const uint32_t* sp = (const uint32_t*)((uintptr_t)&here & ~3u);
	const uint32_t* low = (const uint32_t*)0x20000000;
	pdt_log("membench stack (%s): pointer %p", when, (const void*)sp);
	int run = 0, shown = 0;
	for ( const uint32_t* p = sp - 1; p >= low; --p )
	{
		if ( *p == 0xA5A5A5A5u )
			++run;
		if ( (*p != 0xA5A5A5A5u || p == low) && run )
		{
			if ( run >= 64 && shown++ < 12 )
				pdt_log("membench   0xA5 run %6d bytes at %p..%p (%d bytes below the pointer)", run * 4,
					(const void*)(p + 1), (const void*)(p + 1 + run), (int)((sp - (p + 1 + run)) * 4));
			run = 0;
		}
	}
}
#endif

void membench_run(PlaydateAPI* playdate)
{
	pd = playdate;
#if TARGET_PLAYDATE
	membench_stack_room("membench");
#endif
	const int bigBytes = 1 << 20, smallBytes = 2048, stackBytes = 8192;
	uint32_t* big = pd->system->realloc(NULL, bigBytes);
	uint32_t* small = pd->system->realloc(NULL, smallBytes);
	uint32_t stack[8192 / 4];
	if ( big == NULL || small == NULL )
	{
		pdt_log("membench: no memory");
		return;
	}
	pdt_log("membench heap %p stack %p", (void*)big, (void*)stack);

	report("heap read sequential", readSequential(big, bigBytes, 4), 4.0f * bigBytes / LINE, "line");
	report("heap write sequential", writeSequential(big, bigBytes, 4), 4.0f * bigBytes / LINE, "line");
	makeChase(big, bigBytes);
	report("heap read random 1MB", chase(big, 100000), 100000.0f, "read");
	makeChase(small, smallBytes);
	report("heap read random 2KB", chase(small, 100000), 100000.0f, "read");
	report("stack read sequential", readSequential(stack, stackBytes, 128), 128.0f * stackBytes / LINE, "line");
	report("stack write sequential", writeSequential(stack, stackBytes, 128), 128.0f * stackBytes / LINE, "line");
	makeChase(stack, stackBytes);
	report("stack read random 8KB", chase(stack, 100000), 100000.0f, "read");
	preloadBench(big, bigBytes, small, smallBytes);
#if TARGET_PLAYDATE
	codeBench();
#endif
	pd->system->realloc(big, 0);
	pd->system->realloc(small, 0);
	pdt_log("membench done");
}
