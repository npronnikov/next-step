import { describe, expect, it } from 'vitest'

import { jsonBody } from './client'

describe('jsonBody', () => {
  it('serializes public API payloads', () => {
    expect(jsonBody({ expectedRevision: 3 })).toEqual({ body: '{"expectedRevision":3}' })
  })
})
