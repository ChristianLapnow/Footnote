/**
 * What the browser tab says while this page is open. React moves the tag into the
 * document's head, before the plain "Footnote" of index.html, which shows again as
 * soon as a page without a title of its own is open, such as one that still loads.
 */
export function PageTitle({ children }: { children: string }) {
  return <title>{`${children} - Footnote`}</title>
}
