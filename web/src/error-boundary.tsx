import { Component, type ErrorInfo, type ReactNode } from 'react';
import { Button, Card } from './ui';

/** Ошибка отрисовки экрана не гасит всё приложение: меню остаётся, экран можно перерисовать. */
export class ErrorBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('TrueTrack: ошибка экрана', error, info.componentStack);
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <Card className="p-6">
        <div role="alert">
          <p className="font-medium">Экран не отрисовался</p>
          <p className="mt-1 font-mono text-sm text-muted">{this.state.error.message}</p>
        </div>
        <div className="mt-4 flex gap-2">
          <Button onClick={() => this.setState({ error: null })}>Повторить</Button>
          <Button kind="plain" onClick={() => window.location.reload()}>Перезагрузить страницу</Button>
        </div>
      </Card>
    );
  }
}
