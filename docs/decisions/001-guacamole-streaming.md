# Architectural Decision Record 001: Guacamole for Remote Desktop Streaming

## Status

Accepted

## Context

The web-android-emulator needs to provide a web-based interface to control and view an Android emulator running in a Docker container. The solution must:

1. Stream the Android emulator screen to the browser in real-time
2. Send keyboard and mouse input from the browser to the emulator
3. Run entirely in a browser without requiring native client installation
4. Support configurable quality and performance settings

### Options Considered

#### Option 1: VNC over WebSocket

- Use VNC protocol for screen sharing
- Wrap VNC connection in WebSocket for browser compatibility
- Libraries: web-vnc, noVNC

**Pros:**
- Mature protocol for remote desktop
- Well-understood implementation
- Good community support

**Cons:**
- Requires VNC server on emulator container
- VNC performance can be inconsistent
- No built-in support for input optimization
- No native Guacamole client integration

#### Option 2: Custom RDP Implementation

- Implement Remote Desktop Protocol (RDP) server
- Use web-based RDP client

**Pros:**
- High-quality image rendering
- Built-in compression and optimization

**Cons:**
- Requires IIS or open-source RDP server
- Complex to implement
- Licensing considerations for Microsoft RDP

#### Option 3: Guacamole

- Use Guacamole as middleware between browser and emulator
- Guacamole provides protocol drivers for multiple protocols
- Web-based client built-in

**Pros:**
- Mature, production-ready solution
- Supports multiple protocols (RDP, VNC, SSH, etc.)
- Built-in web client with good performance
- Active community and documentation
- WebSocket support for real-time updates
- Protocol abstraction layer
- Easy to add new protocols

**Cons:**
- Additional container to manage
- Network overhead
- Learning curve for configuration

## Decision

**Guacamole** was selected as the solution for remote desktop streaming.

### Rationale

1. **Maturity and Reliability**: Guacamole is a production-ready solution with a large user base and active development.

2. **Protocol Abstraction**: The protocol driver architecture allows easy switching between VNC, RDP, or other protocols if needed in the future.

3. **Web Client**: Built-in web client eliminates the need for third-party browser plugins or clients.

4. **Performance**: WebSocket support provides low-latency communication for real-time screen updates and input.

5. **Ecosystem**: Well-documented with extensive examples and community support.

## Consequences

### Architectural Implications

1. **Container Requirements**: Additional containers for Guacamole server and Guacd daemon.

2. **Network Configuration**: Service discovery and networking between frontend, backend, Guacamole, and emulator.

3. **Security**: Guacamole credentials must be managed securely via environment variables.

4. **Performance**: HTTP streaming mode provides 30 FPS at configurable quality settings.

### Operational Implications

1. **Deployment Complexity**: Docker Compose configuration required to orchestrate multiple services.

2. **Monitoring**: Health checks needed for Guacamole and Guacd services.

3. **Scaling**: Stateless Guacamole server allows horizontal scaling if needed.

### Future Considerations

1. **Protocol Support**: Additional protocols can be added via Guacamole protocol drivers.

2. **Multi-User**: Guacamole supports multiple concurrent connections to the same session.

3. **Recording**: Built-in session recording capability for debugging or auditing.

## References

- Guacamole Documentation: https://docs.guacamole.org/
- Guacamole GitHub: https://github.com/guacamole/guacamole

---

**Created:** 2026-12-16
**Author:** Starbuck Development Agent
**Reviewed:** N/A
**Approved:** N/A
