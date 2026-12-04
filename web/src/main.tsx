import '@fontsource-variable/manrope/wght.css';
import '@fontsource-variable/literata/opsz.css';
import { QueryClientProvider } from '@tanstack/react-query';
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { App } from './app';
import './index.css';
import { createClient } from './lib/queries';

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={createClient()}><App /></QueryClientProvider>
  </StrictMode>,
);
