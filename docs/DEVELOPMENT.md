# Development Guide

This document provides instructions for developing the web-android-emulator.

## Prerequisites

### System Requirements
- Docker 20.10+
- Docker Compose 2.0+
- 8GB+ RAM (16GB recommended)
- 20GB+ disk space

### Development Tools
- Git
- Code editor (VS Code recommended)
- Optional: Android Studio for emulator debugging

## Local Development Setup

### Option 1: Docker Compose (Recommended)

```bash
# Navigate to repository
cd /workspace/repos/web-android-emulator

# Start all services
docker-compose up -d

# View logs
docker-compose logs -f

# Stop all services
docker-compose down
```

### Option 2: Individual Containers

```bash
# Build and start frontend
cd frontend
docker build -t web-android-emulator-frontend .
docker run -d -p 80:80 --name frontend-standalone web-android-emulator-frontend

# Build and start emulator
cd emulator
docker build -t web-android-emulator-emulator .
docker run -d --name emulator-standalone web-android-emulator-emulator

# Build and start backend
cd backend
docker build -t web-android-emulator-backend .
docker run -d -p 5000:5000 --name backend-standalone web-android-emulator-backend
```

## Development Workflow

### Frontend Development

```bash
cd frontend

# Development mode with hot reload
npm run dev

# Build for production
npm run build

# Run E2E tests
npm run test:e2e:guacamole-http
```

### Backend Development

```bash
cd backend

# Run Flask development server
python app.py

# Run tests
pytest
```

### Emulator Development

The emulator container is built from the Dockerfile in the `emulator/` directory.

```bash
cd emulator

# Build the image
docker build -t web-android-emulator-emulator .

# Test the image
docker run -d --name test-emulator web-android-emulator-emulator

# Check ADB connectivity
adb -s <device-id> devices

# Stop test container
docker stop test-emulator
```

## Build Process

### Docker Images

```bash
# Build frontend
docker-compose build frontend

# Build backend
docker-compose build backend

# Build emulator
docker-compose build emulator

# Rebuild all
docker-compose build --no-cache
```

### Frontend Build

```bash
cd frontend

# Development build (Vite dev server)
npm run dev

# Production build
npm run build

# The build output is in dist/ directory
```

## Testing

### Unit Tests

```bash
# Backend tests
cd backend
pytest

# Frontend tests (if applicable)
cd frontend
npm test
```

### E2E Tests

```bash
cd frontend
npm run test:e2e:guacamole-http
```

### Integration Tests

```bash
# Run with Docker Compose
docker-compose up -d
docker-compose run --rm backend pytest
```

## Debugging

### Frontend Debugging

1. Enable Vite HMR in development mode
2. Use browser DevTools for React debugging
3. Check frontend logs: `docker-compose logs frontend`

### Backend Debugging

1. Enable Flask debug mode in development
2. Use Python logging for backend logs
3. Check backend logs: `docker-compose logs backend`

### Emulator Debugging

1. Use ADB for emulator debugging
2. Check emulator logs: `docker-compose logs emulator`
3. Use Android Studio emulator controls if needed

### Guacamole Debugging

1. Check Guacamole logs: `docker-compose logs guacamole`
2. Verify Guacd connectivity: `docker-compose logs guacd`
3. Test WebSocket connectivity

## Common Development Tasks

### Adding a New API Endpoint

1. Add route in `backend/app.py`
2. Define request handler function
3. Add validation and error handling
4. Test with curl or Postman
5. Add E2E test if applicable

### Modifying the Frontend UI

1. Edit `frontend/src/main.jsx`
2. Use Vite HMR for instant preview
3. Test with Docker Compose
4. Run E2E tests

### Updating Emulator Configuration

1. Modify `emulator/Dockerfile`
2. Update system image or AVD settings
3. Rebuild emulator image
4. Test with new configuration

## Code Style

### Frontend (React)

- Use functional components with hooks
- Follow React best practices
- Use TypeScript if applicable
- Keep components small and focused

### Backend (Python)

- Follow PEP 8 style guide
- Use type hints where possible
- Add docstrings to functions and classes
- Use logging instead of print statements

## Environment Variables

### Development Environment

Create `.env` file in repository root:

```bash
# Frontend
GUACAMOLE_ENDPOINT=http://guacamole:8080/guacamole
GUACAMOLE_USER=admin
GUACAMOLE_PASSWORD=admin

# Backend
GUACAMOLE_URL=http://guacamole:8080/guacamole
GUACAMOLE_USERNAME=admin
GUACAMOLE_PASSWORD=admin
EMULATOR_HOST=emulator
EMULATOR_PORT=5555

# Emulator
EMULATOR_IMAGE=us-docker.pkg.dev/android-emulator-268719/images/30-google-x64-no-metrics:7148297
```

## CI/CD

### Docker Compose for CI

```yaml
# Example GitHub Actions workflow
services:
  test:
    build: .
    command: docker-compose run --rm backend pytest
```

## Troubleshooting

### Emulator won't start

1. Check available disk space
2. Verify Docker memory limits
3. Check emulator logs for errors

### ADB connection fails

1. Verify emulator is running: `docker ps`
2. Check ADB port: `docker-compose logs emulator`
3. Test ADB connectivity manually

### Frontend doesn't connect to backend

1. Verify backend is running
2. Check CORS configuration
3. Verify WebSocket connection

### Guacamole streaming issues

1. Check Guacd is running
2. Verify WebSocket endpoint
3. Check network connectivity between containers

## Performance Optimization

### Frontend
- Enable code splitting in Vite
- Optimize images
- Use lazy loading for heavy components

### Backend
- Use connection pooling for database connections
- Enable compression for API responses
- Cache frequently accessed data

### Emulator
- Allocate appropriate RAM (default 6GB)
- Use x86_64 system image for native performance
- Disable unnecessary features (GSM modem)
