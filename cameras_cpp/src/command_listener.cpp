#include "command_listener.h"

#include <arpa/inet.h>
#include <cerrno>
#include <cstring>
#include <iostream>
#include <netinet/in.h>
#include <sys/socket.h>
#include <unistd.h>

bool parse_control_message(const std::string& text, ControlMessage& out) {
  std::string t = text.substr(0, text.find_first_of("\r\n"));
  out.claimClock = false;
  if (t == "play") {
    out.cmd = StreamCommand::Play;
  } else if (t == "stop") {
    out.cmd = StreamCommand::Stop;
  } else if (t == "quit") {
    out.cmd = StreamCommand::Quit;
  } else if (t == "discover") {
    out.cmd = StreamCommand::Discover;
  } else if (t == "discover sync") {
    out.cmd = StreamCommand::Discover;
    out.claimClock = true;
  } else {
    return false;
  }
  return true;
}

CommandListener::CommandListener(
    uint16_t port, std::function<void(const ControlMessage&)> onCommand,
    std::function<std::string()> statusProvider)
    : onCommand_(onCommand), statusProvider_(statusProvider) {
  fd_ = socket(AF_INET, SOCK_DGRAM, 0);
  if (fd_ < 0) {
    std::cerr << "error: failed to create control socket\n";
    return;
  }

  int reuse = 1;
  setsockopt(fd_, SOL_SOCKET, SO_REUSEADDR, &reuse, sizeof(reuse));

  // Short receive timeout so the loop can observe stop_ for clean shutdown.
  struct timeval tv { 0, 500000 };
  setsockopt(fd_, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));

  sockaddr_in addr {};
  addr.sin_family = AF_INET;
  addr.sin_port = htons(port);
  addr.sin_addr.s_addr = htonl(INADDR_ANY);

  if (bind(fd_, reinterpret_cast<sockaddr*>(&addr), sizeof(addr)) < 0) {
    std::cerr << "error: failed to bind control socket on port " << port << "\n";
    close(fd_);
    fd_ = -1;
    return;
  }

  ok_ = true;
  thread_ = std::thread(&CommandListener::loop, this);
}

CommandListener::~CommandListener() {
  shutdown();
}

void CommandListener::shutdown() {
  stop_.store(true);
  if (thread_.joinable()) {
    thread_.join();
  }
  if (fd_ >= 0) {
    close(fd_);
    fd_ = -1;
  }
}

void CommandListener::loop() {
  char buf[128];
  while (!stop_.load()) {
    sockaddr_in from {};
    socklen_t fromLen = sizeof(from);
    ssize_t len = recvfrom(fd_, buf, sizeof(buf) - 1, 0,
                           reinterpret_cast<sockaddr*>(&from), &fromLen);
    if (len < 0) {
      if (errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR) continue;
      std::cerr << "error: control recvfrom failed\n";
      continue;
    }

    buf[len] = '\0';
    buf[strcspn(buf, "\r\n")] = '\0';

    // The legacy C camera program protocol (cameras/src/input/udp.c) also
    // accepted "gain=" and "exposure=" control commands. Those are not
    // implemented here yet — future work once the central node (processing
    // program) requires runtime exposure/gain tuning.
    ControlMessage msg;
    if (!parse_control_message(buf, msg)) {
      if (buf[0] != '\0') {
        std::cout << "control: unknown command '" << buf << "'\n";
      }
      continue;
    }
    char peer[INET_ADDRSTRLEN] = {0};
    inet_ntop(AF_INET, &from.sin_addr, peer, sizeof(peer));
    msg.peer = peer;

    if (msg.cmd == StreamCommand::Discover && statusProvider_) {
      std::string reply = statusProvider_();
      sendto(fd_, reply.data(), reply.size(), 0,
             reinterpret_cast<sockaddr*>(&from), fromLen);
    }
    onCommand_(msg);
  }
}
