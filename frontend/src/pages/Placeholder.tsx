export default function Placeholder({ title, task }: { title: string; task?: string }) {
  return (
    <section>
      <h1>{title}</h1>
      {task && <p className="muted">Coming in task {task}.</p>}
    </section>
  );
}
