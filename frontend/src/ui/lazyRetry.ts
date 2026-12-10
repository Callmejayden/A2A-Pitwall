import { createElement, lazy, type ComponentType, type LazyExoticComponent } from 'react'

export type RetryableComponent<P extends object> = ComponentType<P> & {
  reset: () => void
}

export function lazyRetry<P extends object>(
  loader: () => Promise<{ default: ComponentType<P> }>,
): RetryableComponent<P> {
  let cached: LazyExoticComponent<ComponentType<P>> | null = null

  function getComponent() {
    if (!cached) {
      cached = lazy(loader)
    }
    return cached
  }

  return Object.assign(
    function LazyRetry(props: P) {
      const Component = getComponent()
      return createElement(Component, props)
    },
    {
      reset() {
        cached = null
      },
    },
  )
}
