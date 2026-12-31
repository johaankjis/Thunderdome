import React from 'react';
import { createRoot } from 'react-dom/client';
import { App } from './App';
import '@fontsource/jersey-15/latin-400.css';
import './styles/theme.css';
import './styles/xmas.css';

const rootEl = document.getElementById('root');
if (!rootEl) {
  throw new Error('Root element #root not found');
}

// The offline preview is one file with no server, so its address cannot follow the pages.
const initialPath = window.location.protocol === 'file:' ? '/' : undefined;

createRoot(rootEl).render(
  <React.StrictMode>
    <App initialPath={initialPath} />
  </React.StrictMode>,
);
