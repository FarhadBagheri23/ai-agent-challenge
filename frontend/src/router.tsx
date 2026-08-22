import { createBrowserRouter } from 'react-router'

import { AppShell } from '@/components/layout/AppShell'
import { ChatPanel } from '@/features/chat/components/ChatPanel'
import { DocumentsPanel } from '@/features/knowledge/components/DocumentsPanel'

export const router = createBrowserRouter([
  {
    path: '/',
    Component: AppShell,
    children: [
      { index: true, Component: ChatPanel },
      { path: 'knowledge', Component: DocumentsPanel },
    ],
  },
])
