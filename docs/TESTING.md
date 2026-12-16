# Testing Guide

This document describes the testing strategy and procedures for the web-android-emulator.

## Testing Strategy

The testing strategy follows a multi-layered approach:

1. **Unit Tests**: Test individual components and functions in isolation
2. **Integration Tests**: Test interactions between services
3. **E2E Tests**: Test complete user workflows in the browser
4. **UI Tests**: Automated visual regression and interaction testing

## Test Types

### Unit Tests

#### Backend (Python)

Located in `backend/` directory.

```bash
cd backend
pytest
```

**Test Coverage:**
- API endpoint handlers
- WebSocket message processing
- Input validation
- Error handling

**Test Framework:**
- pytest
- pytest-cov for coverage reporting

#### Frontend (JavaScript)

Located in `frontend/tests/` directory.

```bash
cd frontend
npm test
```

**Test Coverage:**
- Component rendering
- State management
- Event handlers
- Utility functions

### E2E Tests (End-to-End)

Located in `frontend/tests/e2e/` directory.

```bash
cd frontend
npm run test:e2e:guacamole-http
```

**Test Coverage:**
- Guacamole HTTP video streaming
- Screen rendering
- Control input (keyboard/mouse)
- UI interactions

**Test Framework:**
- Playwright

**Test Files:**
- `guacamole-http-video.spec.mjs`: Tests HTTP streaming functionality
- `log-filter.spec.mjs`: Tests log filtering UI

### Integration Tests

Test interactions between Docker Compose services.

```bash
docker-compose up -d
docker-compose run --rm backend pytest
docker-compose run --rm frontend npm run test:e2e:guacamole-http
```

**Test Coverage:**
- Service connectivity
- API endpoint integration
- WebSocket connections
- Cross-service communication

### UI Tests

Automated browser-based testing.

```bash
cd frontend
npx playwright test
```

**Test Coverage:**
- Visual regression testing
- UI component rendering
- Accessibility testing
- Responsive design validation

## Running Tests

### Full Test Suite

```bash
# Start all services
docker-compose up -d

# Run backend tests
docker-compose run --rm backend pytest

# Run frontend E2E tests
docker-compose run --rm frontend npm run test:e2e:guacamole-http

# Run all tests
docker-compose run --rm test
```

### Individual Test Categories

```bash
# Backend unit tests
pytest backend/

# Frontend E2E tests
npm run test:e2e:guacamole-http

# UI tests
npx playwright test

# Coverage report
pytest --cov=. --cov-report=html
```

## Test Environment

### Docker Compose Test Setup

```yaml
# testbed.sh script sets up test environment
docker-compose up testbed
```

### Emulator Test Setup

```bash
# Start emulator for testing
docker-compose up -d emulator

# Verify ADB connectivity
adb -s <device-id> devices

# Test emulator functionality
adb -s <device-id> shell getprop
```

## Playwright E2E Tests

### Test Configuration

Located in `frontend/playwright.config.mjs`.

**Browser Support:**
- Chromium
- Firefox
- WebKit

**Test Running Modes:**
- Headless (default for CI)
- Visible (for debugging)

### Writing E2E Tests

```javascript
// Example test structure
import { test, expect } from '@playwright/test';

test('should stream video from emulator', async ({ page }) => {
  // Start page
  await page.goto('/');
  
  // Verify initial state
  await expect(page.locator('.emulator-container')).toBeVisible();
  
  // Interact with UI
  await page.click('.start-button');
  
  // Verify video streaming
  await expect(page.locator('.video-stream')).toBeVisible();
});
```

### Running Specific Tests

```bash
# Run all tests
npx playwright test

# Run specific test file
npx playwright test tests/e2e/guacamole-http-video.spec.mjs

# Run with headless mode
npx playwright test --headed

# Run with specific browser
npx playwright test --project=chromium
```

## Test Coverage

### Backend Coverage

```bash
cd backend
pytest --cov=. --cov-report=term-missing
```

**Target Coverage:**
- Lines: 80%
- Branches: 70%
- Statements: 75%

### Frontend Coverage

```bash
cd frontend
npm run test:e2e:guacamole-http -- --reporter=html
```

**Target Coverage:**
- Components: 70%
- Functions: 60%

## Continuous Integration

### GitHub Actions

Tests run automatically on:
- Pull requests
- Pushes to main branch
- Scheduled runs

**Workflow Steps:**
1. Checkout code
2. Build Docker images
3. Start services
4. Run tests
5. Generate coverage reports

### CI Test Commands

```yaml
- name: Run backend tests
  run: docker-compose run --rm backend pytest

- name: Run frontend tests
  run: docker-compose run --rm frontend npm run test:e2e:guacamole-http
```

## Debugging Tests

### Playwright Debugging

```bash
# Run with debug logging
npx playwright test --debug

# Run with video recording
npx playwright test --video=retain-on-failure

# Run with trace recording
npx playwright test --trace=retain-on-failure
```

### Backend Debugging

```bash
# Run with verbose output
pytest -v -s

# Run with traceback
pytest --tb=long

# Run specific test
pytest tests/test_specific.py::test_name
```

## Test Data

### Emulator Test Data

- System Image: Android 36
- AVD: Pixel 5
- Pre-configured settings in Dockerfile

### Test Credentials

```bash
GUACAMOLE_USER=testuser
GUACAMOLE_PASSWORD=testpass
```

## Test Reports

### Coverage Reports

```bash
# HTML coverage report
cd backend
pytest --cov-report=html

# Open in browser
open htmlcov/index.html
```

### Playwright Reports

```bash
# Generate HTML report
npx playwright show-report
```

## Performance Testing

### Load Testing

```bash
# Test API endpoint load
ab -n 1000 -c 100 http://localhost:5000/api/test
```

### Streaming Performance

```bash
# Monitor video streaming quality
docker-compose logs -f emulator | grep -i fps
```

## Troubleshooting

### Tests Fail in CI but Pass Locally

1. Check environment variables
2. Verify Docker network configuration
3. Check service dependencies
4. Review test timeouts

### Playwright Tests Timeout

1. Increase timeout in `playwright.config.mjs`
2. Check emulator startup time
3. Verify network connectivity

### Coverage Reports Inaccurate

1. Ensure all tests run successfully
2. Check coverage configuration
3. Verify test discovery patterns
