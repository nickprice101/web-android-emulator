# Architecture

This document describes the architecture of the web-android-emulator repository.

## Overview

The web-android-emulator is a web-based Android emulator that runs in a browser. It consists of three main components:

1. **Frontend**: A React-based web UI that provides controls for the emulator and displays the Android device screen.
2. **Backend**: A Python Flask API server that communicates with Guacamole for remote desktop access.
3. **Emulator**: A Docker container running the Android emulator with an Android Virtual Device (AVD) pre-configured.

## Component Architecture

### Frontend

The frontend is built with React and Vite, providing a responsive web interface for controlling the Android emulator.

**Technology Stack:**
- React 18.3.1
- Vite 5.4.8
- Playwright for E2E testing

**Key Features:**
- Real-time display of Android device screen via Guacamole HTTP streaming
- Configurable stream quality (720p, 1080p)
- Multiple stream modes (Guacamole HTTP, PNG preview)
- Device profile selection (Phone, TV)
- Log filtering for debugging

**Directory Structure:**
```
frontend/
├── src/
│   └── main.jsx          # Main React application entry point
├── tests/e2e/            # End-to-end tests
├── package.json          # Dependencies and scripts
├── vite.config.js        # Vite build configuration
├── nginx.conf            # Nginx reverse proxy configuration
└── Dockerfile            # Frontend container build
```

### Backend

The backend is a Python Flask application that serves as an API gateway between the frontend and Guacamole.

**Technology Stack:**
- Python 3
- Flask web framework

**Key Features:**
- RESTful API endpoints for emulator control
- WebSocket support for real-time communication
- Guacamole integration for remote desktop streaming
- Health check endpoints for container orchestration

**Key Files:**
- `app.py`: Main Flask application with API routes and WebSocket handlers

### Emulator

The emulator component provides the Android runtime environment.

**Technology Stack:**
- Android Emulator (Google's Android x86 emulator)
- Android SDK (Android 36 with Google APIs)
- Docker container

**Configuration:**
- AVD: Pixel 5 device profile
- System Image: `system-images;android-36;google_apis;x86_64`
- Emulator Binary: Version 37.1.11
- Memory: 6144 MB (6GB)
- No GSM modem (for performance)

**Startup Process:**
1. Base image provides Android SDK and emulator
2. SDK Manager installs platform-tools and system image
3. Emulator binary is manually installed from archive
4. AVD "Pixel2" is created and configured
5. Health check script validates ADB connectivity
6. Emulator starts via `start-emulator.sh`

**Directory Structure:**
```
emulator/
├── Dockerfile            # Emulator container build
├── start-emulator.sh     # Emulator startup script
└── healthcheck-adb-bridge.sh  # ADB health check script
```

## Data Flow

### User Interaction Flow

```
Browser → Frontend (React) → Backend API (Flask/Python) → Guacamole → Emulator
```

### Screen Streaming Flow

```
Emulator → Guacamole → Backend (WebSocket) → Frontend (Canvas rendering)
```

### Control Flow

```
Frontend → Backend API → Guacamole → Emulator (keyboard/mouse input)
```

## Communication Protocols

| Protocol | Purpose | Implementation |
|----------|---------|----------------|
| HTTP/HTTPS | API requests, static assets | Flask, Nginx |
| WebSocket | Real-time Guacamole streaming | Flask-SocketIO |
| ADB | Emulator management | Docker healthcheck, start script |
| Guacamole TCP | Remote desktop protocol | Backend to Guacamole |

## Docker Compose Architecture

The application is containerized and orchestrated using Docker Compose.

```
docker-compose.yml
├── frontend:         React SPA container
├── backend:          Flask API container
├── guacamole:        Guacamole server container
├── emulator:         Android emulator container
└── guacd:            Guacamole daemon container
```

## Dependencies

### Frontend
- React, React-DOM
- Vite (build tool)
- Playwright (E2E testing)

### Backend
- Flask
- Flask-SocketIO
- Flask-CORS

### Emulator
- Android SDK Platform Tools
- Android Emulator Binary
- Android System Image (Android 36)

## Configuration

### Environment Variables

**Frontend:**
- `GUACAMOLE_ENDPOINT`: Guacamole server URL
- `GUACAMOLE_USER`: Default user credentials
- `GUACAMOLE_PASSWORD`: Default user credentials

**Backend:**
- `GUACAMOLE_URL`: Guacamole server address
- `GUACAMOLE_USERNAME`: Authentication username
- `GUACAMOLE_PASSWORD`: Authentication password
- `EMULATOR_HOST`: Emulator container hostname
- `EMULATOR_PORT`: Emulator ADB port

**Emulator:**
- `EMULATOR_IMAGE`: Base Docker image
- `EMULATOR_SYSTEM_IMAGE`: System image specification
- `EMULATOR_PACKAGE_URL`: Emulator binary download URL
- `EMULATOR_PACKAGE_SHA1`: Emulator binary checksum

### Docker Compose Services

| Service | Image | Port Mapping |
|---------|-------|--------------|
| frontend | Build from Dockerfile | 80:80 |
| backend | Build from Dockerfile | 5000:5000 |
| guacamole | guacamole/guacamole | 8080:8080 |
| guacd | guacamole/guacd | 4822:4822 |
| emulator | Build from Dockerfile | 5555:5555 |

## Security Considerations

- Guacamole credentials are configured via environment variables
- CORS is configured for frontend-backend communication
- Emulator runs in isolated Docker container
- Health checks ensure container availability

## Performance Characteristics

- HTTP streaming: 30 FPS at configurable quality
- PNG mode: Lower FPS, higher fidelity
- Emulator: x86_64 architecture for native performance
- Memory allocation: 6GB RAM for Android runtime

## Testing Strategy

- **Unit Tests**: Backend API endpoints
- **E2E Tests**: Frontend Playwright tests for Guacamole HTTP video functionality
- **Integration Tests**: Docker Compose service connectivity
- **UI Tests**: Automated browser interaction testing
