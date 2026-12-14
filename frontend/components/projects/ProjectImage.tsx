/**
 * Image hosts are chosen by the administrator, so they are not proxied through
 * the Next image optimizer. The browser loads them lazily at the rendered size.
 */
export function ProjectImage({ src, title, eager = false }: { src: string; title: string; eager?: boolean }) {
  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={src}
      alt={`${title} 프로젝트 이미지`}
      loading={eager ? "eager" : "lazy"}
      decoding="async"
      className="aspect-[16/10] w-full bg-surface object-cover md:aspect-[16/9]"
    />
  );
}
