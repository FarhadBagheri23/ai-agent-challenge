import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'

import { App } from '@/App'
import './index.css'

// `lang`, `dir` and the dark class are all on <html> in index.html. Set in the
// markup they are correct in the very first frame, which nothing done from
// JavaScript can promise.

const root = document.getElementById('root')
if (!root) throw new Error('index.html is missing #root')

createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
