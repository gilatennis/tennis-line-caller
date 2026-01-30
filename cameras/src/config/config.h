#include <libconfig.h>
#include <cjson/cJSON.h>

typedef struct {
  int camera_id;
  char *camera_position;
  int camera_stream_port; // camera -> central server : camera streams video data to server
  int camera_control_port; // central server -> camera : camera listens to commands from server
  char *central_node_ip;
} Config;

int load_config(Config *config);
void cleanup_config(Config *config);
