import { request } from '@/lib/api'
import type { DocumentList, DocumentOut } from '@/types/api'

export function listDocuments(): Promise<DocumentList> {
  return request<DocumentList>('/v1/documents')
}

export function uploadDocument(file: File): Promise<DocumentOut> {
  const form = new FormData()
  form.append('file', file)
  // No Content-Type header: the browser must set the multipart boundary.
  return request<DocumentOut>('/v1/documents', { method: 'POST', body: form })
}
