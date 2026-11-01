// pdtools.h -- test, log and profiling hooks for Playdate C games, driven by PlaydateAITools' pdtool.
//
// Single header: include it where needed; in exactly one .c file write
//     #define PDTOOLS_IMPLEMENTATION
//     #include "pdtools.h"
//
// The game calls pdt_init() once, pdt_begin_frame() at the start of every update, pdt_end_frame()
// after drawing, and reads its input through pdt_buttons() / pdt_crank_*() / pdt_accelerometer()
// instead of pd->system directly. Then:
//
//   * a test script plays input frame by frame: Data/<bundleID>/pdt/script.txt (copied there by
//     `pdtool sim run --script`), or lines sent over USB with the console's `msg` command
//     (`pdtool device run --script`). The script file is deleted once read.
//   * "pdt ..." lines go to the console (the device's serial port, the Simulator's console) and,
//     in the Simulator, to Data/<bundleID>/pdt/log.txt.
//   * frame times are reported once a second ("pdt fps") and per marked segment ("pdt perf").
//   * `shot NAME` saves the screen as Data/<bundleID>/pdt/shot_NAME.pbm.
//
// Script lines ('#' starts a comment; N frames, or seconds with an 's': "wait 2s"):
//   wait N              do nothing for N frames
//   press B [B...]      buttons down this frame, up the next (a b up down left right)
//   hold B N            button down for N frames
//   down B / up B       button down / up until told otherwise
//   crank D             turn the crank D degrees this frame (+ = clockwise)
//   crankto A           set the crank angle to A degrees
//   dock / undock       the crank's docked state
//   accel X Y Z         accelerometer reading in g; "accel off" uses the sensor again
//   shot NAME           save this frame's screen (the script goes on next frame)
//   mark NAME           start a measured segment (the previous one gets its "pdt perf" line)
//   log TEXT            write TEXT to the log
//   call TEXT           pass TEXT to the game (pdt_set_command_handler)
//   quit                end the segment, log "pdt done" and stop the script
//
// Log lines: "pdt ready", "pdt base 0x...", "pdt fps F frame AVG/MIN/MAX ms | section MS ...",
// "pdt mark NAME", "pdt perf NAME frames N fps F avg A p50 P p95 Q max M ms | section MS ...",
// "pdt shot NAME", "pdt done", "pdt error ...".

#ifndef PDTOOLS_H
#define PDTOOLS_H

#include "pd_api.h"

#ifdef __cplusplus
extern "C" {
#endif

void pdt_init(PlaydateAPI* pd);
void pdt_begin_frame(void);
void pdt_end_frame(void);

void pdt_buttons(PDButtons* current, PDButtons* pushed, PDButtons* released);
float pdt_crank_change(void);
float pdt_crank_angle(void);
int pdt_crank_docked(void);
void pdt_accelerometer(float* x, float* y, float* z);

void pdt_log(const char* fmt, ...);
void pdt_log_to_file(int enable);      // default: on in the Simulator, off on the device (the serial port has it)
void pdt_report_every(float seconds);  // "pdt fps" lines; 0 turns them off (default 1 s)
void pdt_shot(const char* name);
void pdt_mark(const char* name);
int pdt_section_begin(const char* name);  // time a part of the frame; each call reads the clock (~15 us on device)
void pdt_section_end(int section);
void pdt_sections_enable(int on);  // sections timed (the default) or not: pdt_section_begin() then returns -1 at once
void pdt_add_script_line(const char* line);
void pdt_set_command_handler(int (*handler)(const char* command, void* userdata), void* userdata);
int pdt_scripted(void);  // 1 while a script is playing
float pdt_time(void);    // seconds since pdt_init
// The name of the function or variable at an address ("symbol+0x10"), from the Simulator build's
// debug information; "" where there is none (on the device: use pdtool trace's ELF tools).
const char* pdt_symbol(const void* address);

#ifdef __cplusplus
}
#endif

#endif // PDTOOLS_H

#ifdef PDTOOLS_IMPLEMENTATION
#ifndef PDTOOLS_IMPLEMENTED
#define PDTOOLS_IMPLEMENTED

#include <stdarg.h>
#include <stdlib.h>
#include <string.h>

#define PDT_MAX_SECTIONS 16
#define PDT_HIST_BINS 400  // frame times in 0.25 ms bins up to 100 ms

static PlaydateAPI* pdt_pd;
static SDFile* pdt_logfile;
static int pdt_logfile_on =
#if TARGET_SIMULATOR
	1;
#else
	0;
#endif
static float pdt_report_period = 1.0f;

// script
static char** pdt_lines;
static int pdt_line_count, pdt_line_cap, pdt_line_next;
static int pdt_wait_frames;
static float pdt_wait_until;
static int pdt_script_on, pdt_quit, pdt_yield;
static int (*pdt_handler)(const char*, void*);
static void* pdt_handler_ud;

// input this frame
static PDButtons pdt_real_cur, pdt_real_pushed, pdt_real_released;
static PDButtons pdt_cur, pdt_prev, pdt_pushed, pdt_released;
static PDButtons pdt_script_down;
static int pdt_hold_frames[6];
static PDButtons pdt_release_next;
static float pdt_real_crank_change, pdt_script_crank_change, pdt_crank_offset;
static int pdt_dock_override = -1;
static int pdt_accel_override;
static float pdt_accel_xyz[3];

// timing
static float pdt_last_time, pdt_time_base;
static float pdt_period_start, pdt_period_sum, pdt_period_min, pdt_period_max;
static int pdt_period_frames;
static char pdt_segment[64];
static int pdt_seg_frames;
static float pdt_seg_sum, pdt_seg_max;
static unsigned short pdt_hist[PDT_HIST_BINS];
static char pdt_pending_shot[64];

static struct {
	const char* name;
	float started, period, segment;
} pdt_sections[PDT_MAX_SECTIONS];
static int pdt_section_count;
static int pdt_sections_off;

float pdt_time(void)
{
	float t = pdt_pd->system->getElapsedTime();
	// Someone else reset the clock: keep counting from where it was.
	if ( t < pdt_last_time - pdt_time_base )
		pdt_time_base = pdt_last_time;
	pdt_last_time = pdt_time_base + t;
	return pdt_last_time;
}

static void pdt_write_line(const char* text)
{
	pdt_pd->system->logToConsole("%s", text);
	if ( pdt_logfile_on )
	{
		if ( pdt_logfile == NULL )
		{
			pdt_pd->file->mkdir("pdt");
			pdt_logfile = pdt_pd->file->open("pdt/log.txt", kFileWrite);
		}
		if ( pdt_logfile != NULL )
		{
			pdt_pd->file->write(pdt_logfile, text, (unsigned int)strlen(text));
			pdt_pd->file->write(pdt_logfile, "\n", 1);
			pdt_pd->file->flush(pdt_logfile);
		}
	}
}

void pdt_log(const char* fmt, ...)
{
	char* text = NULL;
	va_list args;
	va_start(args, fmt);
	pdt_pd->system->vaFormatString(&text, fmt, args);
	va_end(args);
	if ( text != NULL )
	{
		pdt_write_line(text);
		pdt_pd->system->realloc(text, 0);
	}
}

void pdt_log_to_file(int enable) { pdt_logfile_on = enable; }
void pdt_report_every(float seconds) { pdt_report_period = seconds; }
int pdt_scripted(void) { return pdt_script_on && !pdt_quit; }

void pdt_set_command_handler(int (*handler)(const char*, void*), void* userdata)
{
	pdt_handler = handler;
	pdt_handler_ud = userdata;
}

void pdt_add_script_line(const char* line)
{
	if ( pdt_line_count == pdt_line_cap )
	{
		pdt_line_cap = pdt_line_cap ? pdt_line_cap * 2 : 64;
		pdt_lines = (char**)pdt_pd->system->realloc(pdt_lines, sizeof(char*) * pdt_line_cap);
	}
	size_t n = strlen(line);
	char* copy = (char*)pdt_pd->system->realloc(NULL, n + 1);
	memcpy(copy, line, n + 1);
	pdt_lines[pdt_line_count++] = copy;
	pdt_script_on = 1;
	pdt_quit = 0;
}

static void pdt_on_serial(const char* data)
{
	pdt_add_script_line(data);
}

static void pdt_load_script(void)
{
	FileStat st;
	if ( pdt_pd->file->stat("pdt/script.txt", &st) != 0 || st.isdir )
		return;
	SDFile* f = pdt_pd->file->open("pdt/script.txt", kFileReadData);
	if ( f == NULL )
		return;
	char* text = (char*)pdt_pd->system->realloc(NULL, st.size + 1);
	int got = pdt_pd->file->read(f, text, st.size);
	pdt_pd->file->close(f);
	text[got > 0 ? got : 0] = 0;
	// Read once: a test script never replays on the next normal start of the game.
	pdt_pd->file->unlink("pdt/script.txt", 0);
	char* line = text;
	while ( line != NULL && *line )
	{
		char* end = strchr(line, '\n');
		if ( end != NULL )
			*end = 0;
		size_t n = strlen(line);
		if ( n > 0 && line[n - 1] == '\r' )
			line[n - 1] = 0;
		pdt_add_script_line(line);
		line = end ? end + 1 : NULL;
	}
	pdt_pd->system->realloc(text, 0);
	pdt_log("pdt script %d lines", pdt_line_count);
}

#if TARGET_SIMULATOR && defined(_WIN32) && !defined(PDTOOLS_NO_CRASH_LOG)
// The Simulator dies without a word when the game crashes: log the exception and the call stack
// (with function names and lines from the game's PDB) as "pdt crash" lines first.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <dbghelp.h>
#pragma comment(lib, "dbghelp.lib")

static LONG CALLBACK pdt_on_exception(EXCEPTION_POINTERS* info)
{
	DWORD code = info->ExceptionRecord->ExceptionCode;
	if ( code != EXCEPTION_ACCESS_VIOLATION && code != EXCEPTION_STACK_OVERFLOW && code != EXCEPTION_ILLEGAL_INSTRUCTION &&
	     code != EXCEPTION_INT_DIVIDE_BY_ZERO && code != EXCEPTION_ARRAY_BOUNDS_EXCEEDED && code != EXCEPTION_PRIV_INSTRUCTION )
		return EXCEPTION_CONTINUE_SEARCH;
	static int reported;
	if ( reported++ )
		return EXCEPTION_CONTINUE_SEARCH;
	HANDLE process = GetCurrentProcess();
	SymSetOptions(SYMOPT_LOAD_LINES | SYMOPT_UNDNAME | SYMOPT_DEFERRED_LOADS);
	SymInitialize(process, NULL, TRUE);
	pdt_log("pdt crash 0x%08x at %p (reading/writing %p)", (unsigned int)code, info->ExceptionRecord->ExceptionAddress,
	        info->ExceptionRecord->NumberParameters > 1 ? (void*)info->ExceptionRecord->ExceptionInformation[1] : NULL);
	CONTEXT ctx = *info->ContextRecord;
	STACKFRAME64 frame;
	memset(&frame, 0, sizeof(frame));
	frame.AddrPC.Offset = ctx.Rip;
	frame.AddrPC.Mode = AddrModeFlat;
	frame.AddrFrame.Offset = ctx.Rbp;
	frame.AddrFrame.Mode = AddrModeFlat;
	frame.AddrStack.Offset = ctx.Rsp;
	frame.AddrStack.Mode = AddrModeFlat;
	for ( int depth = 0; depth < 24; ++depth )
	{
		if ( !StackWalk64(IMAGE_FILE_MACHINE_AMD64, process, GetCurrentThread(), &frame, &ctx, NULL, SymFunctionTableAccess64,
		                  SymGetModuleBase64, NULL) || frame.AddrPC.Offset == 0 )
			break;
		char buffer[sizeof(SYMBOL_INFO) + 256];
		SYMBOL_INFO* symbol = (SYMBOL_INFO*)buffer;
		symbol->SizeOfStruct = sizeof(SYMBOL_INFO);
		symbol->MaxNameLen = 255;
		DWORD64 displacement = 0;
		IMAGEHLP_LINE64 line;
		DWORD lineDisplacement = 0;
		line.SizeOfStruct = sizeof(line);
		const char* name = SymFromAddr(process, frame.AddrPC.Offset, &displacement, symbol) ? symbol->Name : "?";
		if ( SymGetLineFromAddr64(process, frame.AddrPC.Offset, &lineDisplacement, &line) )
			pdt_log("pdt crash   %s (%s:%u)", name, line.FileName, (unsigned int)line.LineNumber);
		else
			pdt_log("pdt crash   %s +0x%llx", name, (unsigned long long)displacement);
	}
	if ( pdt_logfile != NULL )
		pdt_pd->file->flush(pdt_logfile);
	return EXCEPTION_CONTINUE_SEARCH;
}
#endif

const char* pdt_symbol(const void* address)
{
#if TARGET_SIMULATOR && defined(_WIN32) && !defined(PDTOOLS_NO_CRASH_LOG)
	static char out[300];
	static int ready;
	HANDLE process = GetCurrentProcess();
	if ( !ready )
	{
		SymSetOptions(SYMOPT_LOAD_LINES | SYMOPT_UNDNAME | SYMOPT_DEFERRED_LOADS);
		SymInitialize(process, NULL, TRUE);
		ready = 1;
	}
	char buffer[sizeof(SYMBOL_INFO) + 256];
	SYMBOL_INFO* symbol = (SYMBOL_INFO*)buffer;
	symbol->SizeOfStruct = sizeof(SYMBOL_INFO);
	symbol->MaxNameLen = 255;
	DWORD64 displacement = 0;
	if ( !SymFromAddr(process, (DWORD64)(uintptr_t)address, &displacement, symbol) )
		return "";
	snprintf(out, sizeof(out), "%s+0x%llx", symbol->Name, (unsigned long long)displacement);
	return out;
#else
	(void)address;
	return "";
#endif
}

void pdt_init(PlaydateAPI* pd)
{
	pdt_pd = pd;
#if TARGET_SIMULATOR && defined(_WIN32) && !defined(PDTOOLS_NO_CRASH_LOG)
	AddVectoredExceptionHandler(1, pdt_on_exception);
#endif
	pdt_time();
	pdt_period_start = pdt_time();
	pdt_period_min = 1e9f;
	pd->file->mkdir("pdt");
	pd->system->setSerialMessageCallback(pdt_on_serial);
	pdt_log("pdt ready");
	// where the code, the caller's stack and the system heap are (which memory is fast)
	{
		volatile int local = 0;
		void* block = pd->system->realloc(NULL, 16);
		pdt_log("pdt base 0x%08x stack 0x%08x heap 0x%08x", (unsigned int)(uintptr_t)&pdt_init,
			(unsigned int)(uintptr_t)&local, (unsigned int)(uintptr_t)block);
		pd->system->realloc(block, 0);
	}
	pdt_load_script();
}

static PDButtons pdt_button_bit(const char* name)
{
	if ( strcmp(name, "a") == 0 ) return kButtonA;
	if ( strcmp(name, "b") == 0 ) return kButtonB;
	if ( strcmp(name, "up") == 0 ) return kButtonUp;
	if ( strcmp(name, "down") == 0 ) return kButtonDown;
	if ( strcmp(name, "left") == 0 ) return kButtonLeft;
	if ( strcmp(name, "right") == 0 ) return kButtonRight;
	return (PDButtons)0;
}

static int pdt_bit_index(PDButtons bit)
{
	int i = 0;
	while ( i < 6 && (1 << i) != (int)bit )
		++i;
	return i;
}

// Splits "word rest" in place: returns the rest (or "").
static char* pdt_split(char* s)
{
	while ( *s && *s != ' ' && *s != '\t' )
		++s;
	if ( *s )
	{
		*s++ = 0;
		while ( *s == ' ' || *s == '\t' )
			++s;
	}
	return s;
}

// "N" frames or "Ns" seconds -> sets the wait.
static void pdt_set_wait(const char* arg)
{
	float v = (float)atof(arg);
	if ( strchr(arg, 's') != NULL )
		pdt_wait_until = pdt_time() + v;
	else
		pdt_wait_frames = (int)v;
}

static void pdt_end_segment(void)
{
	if ( pdt_seg_frames == 0 )
		return;
	int half = pdt_seg_frames / 2, p95 = pdt_seg_frames * 95 / 100, acc = 0;
	float p50ms = -1, p95ms = -1;
	for ( int i = 0; i < PDT_HIST_BINS; ++i )
	{
		acc += pdt_hist[i];
		if ( p50ms < 0 && acc > half ) p50ms = (i + 0.5f) * 0.25f;
		if ( p95ms < 0 && acc > p95 ) p95ms = (i + 0.5f) * 0.25f;
	}
	if ( p50ms < 0 ) p50ms = 100;
	if ( p95ms < 0 ) p95ms = 100;
	float avg = pdt_seg_sum / pdt_seg_frames * 1000.0f;
	char sections[256];
	int len = 0;
	sections[0] = 0;
	for ( int i = 0; i < pdt_section_count && len < 200; ++i )
	{
		char* part = NULL;
		pdt_pd->system->formatString(&part, " | %s %.2f", pdt_sections[i].name, (double)(pdt_sections[i].segment / pdt_seg_frames * 1000.0f));
		if ( part != NULL )
		{
			size_t n = strlen(part);
			if ( len + n < sizeof(sections) )
			{
				memcpy(sections + len, part, n + 1);
				len += (int)n;
			}
			pdt_pd->system->realloc(part, 0);
		}
		pdt_sections[i].segment = 0;
	}
	pdt_log("pdt perf %s frames %d fps %.1f avg %.2f p50 %.2f p95 %.2f max %.2f ms%s", pdt_segment[0] ? pdt_segment : "-",
	        pdt_seg_frames, (double)(1000.0f / avg), (double)avg, (double)p50ms, (double)p95ms, (double)(pdt_seg_max * 1000.0f), sections);
	pdt_seg_frames = 0;
	pdt_seg_sum = pdt_seg_max = 0;
	memset(pdt_hist, 0, sizeof(pdt_hist));
}

void pdt_mark(const char* name)
{
	pdt_end_segment();
	size_t n = strlen(name);
	if ( n >= sizeof(pdt_segment) ) n = sizeof(pdt_segment) - 1;
	memcpy(pdt_segment, name, n);
	pdt_segment[n] = 0;
	pdt_log("pdt mark %s", pdt_segment);
}

void pdt_shot(const char* name)
{
	size_t n = strlen(name);
	if ( n >= sizeof(pdt_pending_shot) ) n = sizeof(pdt_pending_shot) - 1;
	memcpy(pdt_pending_shot, name, n);
	pdt_pending_shot[n] = 0;
}

static void pdt_save_shot(void)
{
	char* path = NULL;
	pdt_pd->system->formatString(&path, "pdt/shot_%s.pbm", pdt_pending_shot);
	static unsigned char pbm[11 + LCD_ROWS * (LCD_COLUMNS / 8)];
	memcpy(pbm, "P4\n400 240\n", 11);
	const uint8_t* frame = pdt_pd->graphics->getFrame();
	for ( int y = 0; y < LCD_ROWS; ++y )
		for ( int x = 0; x < LCD_COLUMNS / 8; ++x )
			pbm[11 + y * (LCD_COLUMNS / 8) + x] = (unsigned char)~frame[y * LCD_ROWSIZE + x];  // PBM: 1 = black
	SDFile* f = pdt_pd->file->open(path, kFileWrite);
	if ( f != NULL )
	{
		pdt_pd->file->write(f, pbm, sizeof(pbm));
		pdt_pd->file->close(f);
		pdt_log("pdt shot %s", pdt_pending_shot);
	}
	else
		pdt_log("pdt error shot %s: %s", pdt_pending_shot, pdt_pd->file->geterr());
	pdt_pd->system->realloc(path, 0);
	pdt_pending_shot[0] = 0;
}

static void pdt_run_line(char* line)
{
	while ( *line == ' ' || *line == '\t' )
		++line;
	if ( *line == 0 || *line == '#' )
		return;
	char* arg = pdt_split(line);
	if ( strcmp(line, "wait") == 0 )
		pdt_set_wait(arg);
	else if ( strcmp(line, "press") == 0 )
	{
		while ( *arg )
		{
			char* rest = pdt_split(arg);
			PDButtons bit = pdt_button_bit(arg);
			if ( bit == 0 ) pdt_log("pdt error no button '%s'", arg);
			pdt_script_down = (PDButtons)(pdt_script_down | bit);
			pdt_release_next = (PDButtons)(pdt_release_next | bit);
			arg = rest;
		}
	}
	else if ( strcmp(line, "hold") == 0 )
	{
		char* frames = pdt_split(arg);
		PDButtons bit = pdt_button_bit(arg);
		if ( bit != 0 )
		{
			pdt_script_down = (PDButtons)(pdt_script_down | bit);
			pdt_hold_frames[pdt_bit_index(bit)] = *frames ? atoi(frames) : 1;
		}
		else pdt_log("pdt error no button '%s'", arg);
	}
	else if ( strcmp(line, "down") == 0 )
		pdt_script_down = (PDButtons)(pdt_script_down | pdt_button_bit(arg));
	else if ( strcmp(line, "up") == 0 )
		pdt_script_down = (PDButtons)(pdt_script_down & ~pdt_button_bit(arg));
	else if ( strcmp(line, "crank") == 0 )
		pdt_script_crank_change += (float)atof(arg);
	else if ( strcmp(line, "crankto") == 0 )
	{
		float target = (float)atof(arg), now = pdt_crank_angle();
		float d = target - now;
		while ( d > 180 ) d -= 360;
		while ( d < -180 ) d += 360;
		pdt_script_crank_change += d;
	}
	else if ( strcmp(line, "dock") == 0 )
		pdt_dock_override = 1;
	else if ( strcmp(line, "undock") == 0 )
		pdt_dock_override = 0;
	else if ( strcmp(line, "accel") == 0 )
	{
		if ( strncmp(arg, "off", 3) == 0 )
			pdt_accel_override = 0;
		else
		{
			char* y = pdt_split(arg);
			char* z = pdt_split(y);
			pdt_accel_xyz[0] = (float)atof(arg);
			pdt_accel_xyz[1] = (float)atof(y);
			pdt_accel_xyz[2] = (float)atof(z);
			pdt_accel_override = 1;
		}
	}
	else if ( strcmp(line, "shot") == 0 )
	{
		// One screenshot per frame: the script goes on with the next frame.
		pdt_shot(*arg ? arg : "screen");
		pdt_yield = 1;
	}
	else if ( strcmp(line, "mark") == 0 )
		pdt_mark(arg);
	else if ( strcmp(line, "log") == 0 )
		pdt_log("pdt log %s", arg);
	else if ( strcmp(line, "call") == 0 )
	{
		if ( pdt_handler == NULL || !pdt_handler(arg, pdt_handler_ud) )
			pdt_log("pdt error call '%s' not handled", arg);
	}
	else if ( strcmp(line, "quit") == 0 )
		pdt_quit = 1;
	else
		pdt_log("pdt error unknown script command '%s'", line);
}

static void pdt_step_script(void)
{
	if ( !pdt_script_on || pdt_quit )
		return;
	if ( pdt_wait_frames > 0 )
	{
		--pdt_wait_frames;
		return;
	}
	if ( pdt_wait_until > 0 )
	{
		if ( pdt_time() < pdt_wait_until )
			return;
		pdt_wait_until = 0;
	}
	pdt_yield = 0;
	while ( pdt_line_next < pdt_line_count && pdt_wait_frames == 0 && pdt_wait_until == 0 && !pdt_quit && !pdt_yield )
		pdt_run_line(pdt_lines[pdt_line_next++]);
}

void pdt_begin_frame(void)
{
	pdt_pd->system->getButtonState(&pdt_real_cur, &pdt_real_pushed, &pdt_real_released);
	pdt_real_crank_change = pdt_pd->system->getCrankChange();
	pdt_script_crank_change = 0;

	// Script buttons pressed last frame go up now; held ones count down.
	pdt_script_down = (PDButtons)(pdt_script_down & ~pdt_release_next);
	pdt_release_next = (PDButtons)0;
	for ( int i = 0; i < 6; ++i )
	{
		if ( pdt_hold_frames[i] > 0 && --pdt_hold_frames[i] == 0 )
			pdt_script_down = (PDButtons)(pdt_script_down & ~(1 << i));
	}
	pdt_step_script();
	pdt_crank_offset += pdt_script_crank_change;

	pdt_prev = pdt_cur;
	pdt_cur = (PDButtons)(pdt_real_cur | pdt_script_down);
	pdt_pushed = (PDButtons)((pdt_cur & ~pdt_prev) | pdt_real_pushed);
	pdt_released = (PDButtons)((pdt_prev & ~pdt_cur) | pdt_real_released);
}

void pdt_end_frame(void)
{
	if ( pdt_pending_shot[0] )
		pdt_save_shot();

	// A frame's time runs from one pdt_end_frame() to the next: game, system and display together.
	float now = pdt_time();
	static float last_end = -1;
	if ( last_end >= 0 )
	{
		float frame = now - last_end;
		pdt_period_sum += frame;
		pdt_period_frames++;
		if ( frame < pdt_period_min ) pdt_period_min = frame;
		if ( frame > pdt_period_max ) pdt_period_max = frame;
		pdt_seg_sum += frame;
		pdt_seg_frames++;
		if ( frame > pdt_seg_max ) pdt_seg_max = frame;
		int bin = (int)(frame * 1000.0f * 4.0f);
		if ( bin >= PDT_HIST_BINS ) bin = PDT_HIST_BINS - 1;
		if ( pdt_hist[bin] < 65535 ) pdt_hist[bin]++;
	}
	last_end = now;

	if ( pdt_report_period > 0 && now - pdt_period_start >= pdt_report_period && pdt_period_frames > 0 )
	{
		char sections[256];
		int len = 0;
		sections[0] = 0;
		for ( int i = 0; i < pdt_section_count && len < 200; ++i )
		{
			char* part = NULL;
			pdt_pd->system->formatString(&part, " | %s %.2f", pdt_sections[i].name, (double)(pdt_sections[i].period / pdt_period_frames * 1000.0f));
			if ( part != NULL )
			{
				size_t n = strlen(part);
				if ( len + n < sizeof(sections) )
				{
					memcpy(sections + len, part, n + 1);
					len += (int)n;
				}
				pdt_pd->system->realloc(part, 0);
			}
			pdt_sections[i].period = 0;
		}
		float avg = pdt_period_sum / pdt_period_frames;
		pdt_log("pdt fps %.1f frame %.2f/%.2f/%.2f ms%s", (double)(pdt_period_frames / (now - pdt_period_start)), (double)(avg * 1000.0f),
		        (double)(pdt_period_min * 1000.0f), (double)(pdt_period_max * 1000.0f), sections);
		pdt_period_start = now;
		pdt_period_sum = pdt_period_max = 0;
		pdt_period_min = 1e9f;
		pdt_period_frames = 0;
	}

	if ( pdt_quit == 1 )
	{
		pdt_end_segment();
		pdt_log("pdt done");
		pdt_quit = 2;
	}
}

void pdt_buttons(PDButtons* current, PDButtons* pushed, PDButtons* released)
{
	if ( current ) *current = pdt_cur;
	if ( pushed ) *pushed = pdt_pushed;
	if ( released ) *released = pdt_released;
}

float pdt_crank_change(void)
{
	return pdt_real_crank_change + pdt_script_crank_change;
}

float pdt_crank_angle(void)
{
	float a = pdt_pd->system->getCrankAngle() + pdt_crank_offset;
	while ( a >= 360 ) a -= 360;
	while ( a < 0 ) a += 360;
	return a;
}

int pdt_crank_docked(void)
{
	return pdt_dock_override >= 0 ? pdt_dock_override : pdt_pd->system->isCrankDocked();
}

void pdt_accelerometer(float* x, float* y, float* z)
{
	if ( pdt_accel_override )
	{
		*x = pdt_accel_xyz[0];
		*y = pdt_accel_xyz[1];
		*z = pdt_accel_xyz[2];
	}
	else
		pdt_pd->system->getAccelerometer(x, y, z);
}

void pdt_sections_enable(int on)
{
	pdt_sections_off = !on;
}

int pdt_section_begin(const char* name)
{
	if ( pdt_sections_off )
		return -1;
	// names are string literals: their pointers first (strcmp over every section, every call,
	// showed in device traces)
	int i = 0;
	while ( i < pdt_section_count && pdt_sections[i].name != name )
		++i;
	if ( i == pdt_section_count )
	{
		i = 0;
		while ( i < pdt_section_count && strcmp(pdt_sections[i].name, name) != 0 )
			++i;
	}
	if ( i == pdt_section_count )
	{
		if ( pdt_section_count == PDT_MAX_SECTIONS )
			return -1;
		pdt_sections[i].name = name;
		pdt_section_count++;
	}
	pdt_sections[i].started = pdt_time();
	return i;
}

void pdt_section_end(int section)
{
	if ( section < 0 )
		return;
	float d = pdt_time() - pdt_sections[section].started;
	pdt_sections[section].period += d;
	pdt_sections[section].segment += d;
}

#if TARGET_PLAYDATE && !defined(PDTOOLS_NO_SYSCALL_STUBS)
// newlib's stdio, abort() and string-to-number code reference these system calls, which the Playdate
// does not have (files go through pd->file). Weak, so a game's own stubs take precedence.
#include <errno.h>
#include <sys/stat.h>
__attribute__((weak)) int _close(int fd) { (void)fd; errno = EBADF; return -1; }
__attribute__((weak)) int _lseek(int fd, int off, int whence) { (void)fd; (void)off; (void)whence; return 0; }
__attribute__((weak)) int _read(int fd, char* buf, int len) { (void)fd; (void)buf; (void)len; return 0; }
__attribute__((weak)) int _write(int fd, const char* buf, int len) { (void)fd; (void)buf; return len; }
__attribute__((weak)) int _fstat(int fd, struct stat* st) { (void)fd; st->st_mode = S_IFCHR; return 0; }
__attribute__((weak)) int _isatty(int fd) { (void)fd; return 1; }
__attribute__((weak)) int _kill(int pid, int sig) { (void)pid; (void)sig; errno = EINVAL; return -1; }
__attribute__((weak)) int _getpid(void) { return 1; }
__attribute__((weak, noreturn)) void _exit(int code)
{
	if ( pdt_pd != NULL )
		pdt_pd->system->error("exit(%d)", code);
	for ( ;; ) {}
}
#endif

#endif // PDTOOLS_IMPLEMENTED
#endif // PDTOOLS_IMPLEMENTATION
