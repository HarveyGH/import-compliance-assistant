import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach } from 'vitest'

// Adds checks like expect(element).toBeInTheDocument() to expect().
// (The import line above does that.)

// Remove whatever one test drew before the next test starts.
afterEach(() => {
  cleanup()
})

// The fake browser (jsdom) has no scrolling, so give the chat page a do-nothing version.
Element.prototype.scrollIntoView = () => {}
