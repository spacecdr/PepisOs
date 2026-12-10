/* Forward the Libretro API, suppressing native 1/2 keyboard events in MAME.
 * The frontend maps these keys to RetroPad Start/Select. This avoids 2 also
 * starting player two through MAME's simultaneous native-keyboard path. */
#include <libretro.h>
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
static void *core;
static retro_input_state_t frontend_input;
static void (*core_keyboard)(bool,unsigned,uint32_t,uint16_t);
static retro_environment_t frontend_environment;
static void *symbol(const char *name) {
 if (!core) core=dlopen(CORE_PATH,RTLD_NOW|RTLD_LOCAL);
 if (!core) {fprintf(stderr,"PepisOs core load failed\n");abort();}
 void *fn=dlsym(core,name);
 if (!fn) {fprintf(stderr,"PepisOs missing core API: %s\n",name);abort();}
 return fn;
}
static int16_t input(unsigned port,unsigned device,unsigned index,unsigned id) {
 if ((device&RETRO_DEVICE_MASK)==RETRO_DEVICE_KEYBOARD && (id==RETROK_1 || id==RETROK_2)) return 0;
 return frontend_input(port,device,index,id);
}
static void keyboard(bool down,unsigned key,uint32_t character,uint16_t modifiers) {
 if (key!=RETROK_1 && key!=RETROK_2 && core_keyboard) core_keyboard(down,key,character,modifiers);
}
static bool environment(unsigned cmd,void *data) {
 if (cmd==RETRO_ENVIRONMENT_SET_KEYBOARD_CALLBACK && data) {
  struct retro_keyboard_callback cb=*(struct retro_keyboard_callback *)data;
  core_keyboard=cb.callback;cb.callback=keyboard;
  return frontend_environment(cmd,&cb);
 }
 return frontend_environment(cmd,data);
}
void retro_set_environment(retro_environment_t cb) {frontend_environment=cb;((void(*)(retro_environment_t))symbol("retro_set_environment"))(environment);}
void retro_set_input_state(retro_input_state_t cb) {frontend_input=cb;((void(*)(retro_input_state_t))symbol("retro_set_input_state"))(input);}
#define VOID0(name) void name(void){((void(*)(void))symbol(#name))();}
#define RET0(type,name) type name(void){return ((type(*)(void))symbol(#name))();}
#define VOID1(name,type) void name(type value){((void(*)(type))symbol(#name))(value);}
VOID1(retro_set_video_refresh,retro_video_refresh_t)
VOID1(retro_set_audio_sample,retro_audio_sample_t)
VOID1(retro_set_audio_sample_batch,retro_audio_sample_batch_t)
VOID1(retro_set_input_poll,retro_input_poll_t)
VOID0(retro_init) VOID0(retro_deinit) VOID0(retro_reset) VOID0(retro_run)
VOID0(retro_cheat_reset) VOID0(retro_unload_game)
RET0(unsigned,retro_api_version) RET0(size_t,retro_serialize_size) RET0(unsigned,retro_get_region)
VOID1(retro_get_system_info,struct retro_system_info *)
VOID1(retro_get_system_av_info,struct retro_system_av_info *)
bool retro_load_game(const struct retro_game_info *g){return ((bool(*)(const struct retro_game_info *))symbol("retro_load_game"))(g);}
bool retro_load_game_special(unsigned t,const struct retro_game_info *g,size_t n){return ((bool(*)(unsigned,const struct retro_game_info *,size_t))symbol("retro_load_game_special"))(t,g,n);}
void retro_set_controller_port_device(unsigned p,unsigned d){((void(*)(unsigned,unsigned))symbol("retro_set_controller_port_device"))(p,d);}
bool retro_serialize(void *p,size_t s){return ((bool(*)(void *,size_t))symbol("retro_serialize"))(p,s);}
bool retro_unserialize(const void *p,size_t s){return ((bool(*)(const void *,size_t))symbol("retro_unserialize"))(p,s);}
void retro_cheat_set(unsigned i,bool e,const char *c){((void(*)(unsigned,bool,const char *))symbol("retro_cheat_set"))(i,e,c);}
void *retro_get_memory_data(unsigned i){return ((void *(*)(unsigned))symbol("retro_get_memory_data"))(i);}
size_t retro_get_memory_size(unsigned i){return ((size_t(*)(unsigned))symbol("retro_get_memory_size"))(i);}
