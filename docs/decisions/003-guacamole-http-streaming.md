# Architectural Decision Record 003: Guacamole HTTP Streaming Mode

## Status

Accepted

## Context

The web-android-emulator needs to stream the Android emulator display to the browser. Guacamole provides multiple streaming modes and protocols.

### Requirements

1. Real-time screen streaming from Android emulator to browser
2. Keyboard and mouse input from browser to emulator
3. Configurable quality and performance settings
4. Reasonable bandwidth usage
5. Acceptable latency for interactive use

### Options Considered

#### Option 1: Guacamole RDP Protocol

- Use RDP protocol driver in Guacamole
- Connect emulator to RDP server
- Stream RDP to browser

**Pros:**
- High-quality image rendering
- Built-in compression
- Hardware acceleration support

**Cons:**
- Requires RDP server on emulator container
- RDP server adds complexity
- Emulator doesn't natively support RDP
- Requires additional RDP server setup (FreeRDP, xrdp)

#### Option 2: Guacamole VNC Protocol

- Use VNC protocol driver in Guacamole
- Connect emulator to VNC server
- Stream VNC to browser

**Pros:**
- Simple to implement
- VNC server readily available (TigerVNC, TightVNC)
- Guacamole has good VNC support

**Cons:**
- VNC performance can be inconsistent
- No built-in compression optimization
- Higher latency than HTTP
- VNC server adds complexity to container

#### Option 3: Guacamole HTTP Protocol

- Use HTTP protocol driver in Guacamole
- Capture emulator screen periodically
- Serve captured frames via HTTP
- Browser renders frames using Canvas

**Pros:**
- No additional server required on emulator container
- Lower latency (direct HTTP from emulator)
- Configurable frame rate and quality
- Built into Guacamole (no extra dependencies)
- Works with headless emulators
- Simpler container architecture

**Cons:**
- Lower maximum FPS (30 FPS configured)
- Higher bandwidth usage at high resolutions
- CPU-intensive on emulator side
- Limited to 30 FPS by default configuration

## Decision

**Guacamole HTTP protocol** was selected for screen streaming.

### Rationale

1. **Simplicity**: No additional server (RDP/VNC) required on the emulator container.

2. **Headless Compatibility**: Android emulator runs headless, making screen capture straightforward.

3. **Configurable**: Frame rate and quality can be tuned based on network conditions.

4. **Performance**: HTTP streaming at 30 FPS provides acceptable interactivity for most use cases.

5. **No Additional Dependencies**: Reduces container complexity and attack surface.

6. **Browser Compatibility**: HTTP protocol works with all modern browsers.

## Consequences

### Architectural Implications

1. **Screenshot Capture**: Emulator must capture screenshots periodically (every 1000ms configured).

2. **HTTP Server**: Requires HTTP server on emulator to serve screenshots.

3. **Frame Processing**: Frontend receives frames and renders them to Canvas element.

4. **Input Handling**: Mouse and keyboard events sent via WebSocket to Guacamole, forwarded to emulator.

### Operational Implications

1. **Bandwidth**: At 1080p and 30 FPS, bandwidth usage is approximately 5-10 Mbps.

2. **Latency**: Network latency affects real-time interaction quality.

3. **CPU Usage**: Screenshot capture adds CPU load to emulator.

4. **Configuration**: Quality settings (resolution, FPS) must be configured in frontend.

### Development Implications

1. **Frontend Rendering**: Canvas-based rendering in frontend requires optimization.

2. **Quality Settings**: Users can select quality (720p, 1080p) affecting performance.

3. **Network Considerations**: HTTP protocol works better on high-bandwidth connections.

### Future Considerations

1. **Adaptive Bitrate**: Could implement adaptive quality based on network conditions.

2. **Higher FPS**: Could increase FPS for better interactivity at cost of bandwidth.

3. **Protocol Switching**: Could add RDP/VNC as alternative for specific use cases.

4. **WebRTC**: Could consider WebRTC for lower-latency streaming in future.

## Configuration

### Frontend Settings

```javascript
const GUACAMOLE_HTTP_TARGET_FPS = 30;
const GUACAMOLE_HTTP_BIT_RATE = 6_000_000;  // 6 Mbps
const DEFAULT_GUACAMOLE_HTTP_MAX_SIZE = 720;
```

### Quality Options

- 720p: Lower bandwidth, acceptable for most use cases
- 1080p: Higher quality, requires more bandwidth

## References

- Guacamole HTTP Protocol: https://docs.guacamole.org/pro/latest/reference/api/org/apache/guacamole/client/protocol/http/
- Guacamole Protocol Drivers: https://github.com/guacamole/guacamole/tree/main/extensions

---

**Created:** 2026-12-16
**Author:** Starbuck Development Agent
**Reviewed:** N/A
**Approved:** N/A
