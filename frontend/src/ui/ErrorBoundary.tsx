import { Component, type ErrorInfo, type ReactNode } from 'react'

type ErrorBoundaryProps = {
  children: ReactNode
  onReset?: () => void
  onUnmountWithError?: () => void
  resetLabel?: string
  title?: string
}

type ErrorBoundaryState = {
  hasError: boolean
}

export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = { hasError: false }

  static getDerivedStateFromError(): ErrorBoundaryState {
    return { hasError: true }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('View failed to render:', error, info.componentStack)
  }

  componentWillUnmount() {
    if (this.state.hasError) {
      this.props.onUnmountWithError?.()
    }
  }

  handleReset = () => {
    this.props.onReset?.()
    this.setState({ hasError: false })
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="error-fallback" role="alert">
          <div>
            <h2>{this.props.title ?? 'Unable to open this view'}</h2>
            <p>Something went wrong while loading this screen. Your saved network is still intact.</p>
            <button type="button" className="secondary" onClick={this.handleReset}>
              {this.props.resetLabel ?? 'Back to network'}
            </button>
          </div>
        </div>
      )
    }
    return this.props.children
  }
}
