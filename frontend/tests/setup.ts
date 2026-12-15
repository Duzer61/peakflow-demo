import '@testing-library/jest-dom/vitest';
import { cleanup } from '@testing-library/react';
import { afterEach } from 'vitest';

afterEach(cleanup);

// Любое обращение к сети требует отдельного локального обработчика в будущем тесте.
globalThis.fetch = async () => { throw new Error('Network disabled in component tests'); };
