import type { StateStorage } from 'zustand/middleware'

let warnedStorage = false

const warnStorage = (error: unknown) => {
  if (warnedStorage) return
  warnedStorage = true
  console.warn('Browser storage is unavailable; changes will not persist.', error)
}

export const safeLocalStorage: StateStorage = {
  getItem: (name) => {
    try {
      return window.localStorage.getItem(name)
    } catch (error) {
      warnStorage(error)
      return null
    }
  },
  setItem: (name, value) => {
    try {
      window.localStorage.setItem(name, value)
    } catch (error) {
      warnStorage(error)
    }
  },
  removeItem: (name) => {
    try {
      window.localStorage.removeItem(name)
    } catch (error) {
      warnStorage(error)
    }
  },
}

export const readSessionItem = (key: string): string | null => {
  try {
    return window.sessionStorage.getItem(key)
  } catch (error) {
    warnStorage(error)
    return null
  }
}

export const writeSessionItem = (key: string, value: string): void => {
  try {
    window.sessionStorage.setItem(key, value)
  } catch (error) {
    warnStorage(error)
  }
}

export const createId = (): string => {
  if (typeof crypto !== 'undefined') {
    if (typeof crypto.randomUUID === 'function') return crypto.randomUUID()
    if (typeof crypto.getRandomValues === 'function') {
      const bytes = new Uint8Array(16)
      crypto.getRandomValues(bytes)
      bytes[6] = (bytes[6] & 0x0f) | 0x40
      bytes[8] = (bytes[8] & 0x3f) | 0x80
      const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('')
      return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`
    }
  }
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`
}

export const UNSAFE_KEYS = new Set(['__proto__', 'constructor', 'prototype'])

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}
