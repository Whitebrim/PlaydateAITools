// selftest -- a small game to check PlaydateAITools end to end: script input, screenshots,
// frame times, the trace's load offset. `call load N` adds N units of busy work per frame;
// `call resetclock 1` resets the elapsed-time clock every frame, as some games do (the frame
// times must not change); `call membench` measures the device's memories (membench.c).

#include <math.h>
#include <stdlib.h>
#include <string.h>

#include "pd_api.h"

#define PDTOOLS_IMPLEMENTATION
#include "pdtools.h"

static PlaydateAPI* pd;
static LCDFont* font;
static int load;
static int resetClock;
static float x = 200, y = 120;
static int presses;

void membench_run(PlaydateAPI* playdate);
void membench_stack_room(const char* when);
static int benchPending;

static int command(const char* text, void* userdata)
{
	(void)userdata;
	if ( strncmp(text, "load ", 5) == 0 )
	{
		load = atoi(text + 5);
		pdt_log("selftest load %d", load);
		return 1;
	}
	if ( strncmp(text, "resetclock ", 11) == 0 )
	{
		resetClock = atoi(text + 11);
		pdt_log("selftest resetclock %d", resetClock);
		return 1;
	}
	if ( strcmp(text, "membench") == 0 )
	{
		benchPending = 1;  // run from the update callback, on its stack
		return 1;
	}
	return 0;
}

static void busy_work(void)
{
	volatile float acc = 0;
	for ( int i = 0; i < load * 1000; ++i )
		acc += sinf((float)i * 0.001f);
}

static int update(void* userdata)
{
	(void)userdata;
	if ( resetClock )
		pd->system->resetElapsedTime();
	pdt_begin_frame();
	if ( benchPending )
	{
		benchPending = 0;
		membench_run(pd);
	}

	PDButtons current, pushed;
	pdt_buttons(&current, &pushed, NULL);
	if ( current & kButtonLeft ) x -= 4;
	if ( current & kButtonRight ) x += 4;
	if ( current & kButtonUp ) y -= 4;
	if ( current & kButtonDown ) y += 4;
	if ( pushed & (kButtonA | kButtonB) ) presses++;
	float ax, ay, az;
	pdt_accelerometer(&ax, &ay, &az);
	x += ax * 4;
	y += ay * 4;
	if ( x < 0 ) x = 0;
	if ( x > 399 ) x = 399;
	if ( y < 0 ) y = 0;
	if ( y > 239 ) y = 239;

	int work = pdt_section_begin("work");
	busy_work();
	pdt_section_end(work);

	int draw = pdt_section_begin("draw");
	pd->graphics->clear(kColorWhite);
	float angle = pdt_crank_angle() * 3.14159265f / 180.0f;
	pd->graphics->drawLine(200, 120, 200 + (int)(sinf(angle) * 100), 120 - (int)(cosf(angle) * 100), 3, kColorBlack);
	pd->graphics->fillEllipse((int)x - 8, (int)y - 8, 16, 16, 0, 360, kColorBlack);
	char* text = NULL;
	pd->system->formatString(&text, "crank %d%s  A/B %d  load %d", (int)pdt_crank_angle(), pdt_crank_docked() ? " docked" : "", presses, load);
	pd->graphics->setFont(font);
	pd->graphics->drawText(text, strlen(text), kASCIIEncoding, 4, 4);
	pd->system->realloc(text, 0);
	pdt_section_end(draw);

	pdt_end_frame();
	return 1;
}

#ifdef _WINDLL
__declspec(dllexport)
#endif
int eventHandler(PlaydateAPI* playdate, PDSystemEvent event, uint32_t arg)
{
	(void)arg;
	if ( event == kEventInit )
	{
		pd = playdate;
		const char* err = NULL;
		font = pd->graphics->loadFont("/System/Fonts/Asheville-Sans-14-Bold.pft", &err);
		pd->display->setRefreshRate(50);
		pd->system->setPeripheralsEnabled(kAccelerometer);
		pdt_init(pd);
#if TARGET_PLAYDATE
		membench_stack_room("init");
#endif
		pdt_set_command_handler(command, NULL);
		pd->system->setUpdateCallback(update, NULL);
	}
	return 0;
}
