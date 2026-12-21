export async function register() {
  if (process.env.NEXT_RUNTIME === 'nodejs') {
    const { migrate } = await import('./lib/db');
    await migrate();
    const { startDispatcher } = await import('./lib/dispatcher');
    await startDispatcher();
  }
}
