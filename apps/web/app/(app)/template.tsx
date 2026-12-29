/** Runs again on every page change, so each page's blocks rise into place one after another. */
export default function Template({ children }: { children: React.ReactNode }) {
  return <div className="enter">{children}</div>;
}
