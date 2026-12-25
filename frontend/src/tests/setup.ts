import '@testing-library/jest-dom';

// jsdom lacks native HTMLCanvasElement 2D context implementation.
Object.defineProperty(HTMLCanvasElement.prototype, 'getContext', {
  value: () => null,
});
