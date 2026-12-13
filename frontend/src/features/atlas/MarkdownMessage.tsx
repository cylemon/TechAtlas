import ReactMarkdown, { type Components } from "react-markdown";
import remarkBreaks from "remark-breaks";
import remarkGfm from "remark-gfm";

function safeUrlTransform(url: string): string {
  if (/^(https?:|mailto:)/i.test(url)) return url;
  return "";
}

const components: Components = {
  a({ href, children }) {
    if (!href) return <span>{children}</span>;
    return (
      <a
        href={href}
        target="_blank"
        rel="noreferrer"
        className="font-medium text-brand hover:underline"
      >
        {children}
      </a>
    );
  },
  table({ children }) {
    return (
      <div className="atlas-markdown-table">
        <table>{children}</table>
      </div>
    );
  },
  img({ alt }) {
    // Never fetch remote images in a local-first app; keep the alternative
    // text so the answer remains readable.
    return (
      <span className="text-caption text-muted">
        [图片：{alt || "未命名"}]
      </span>
    );
  },
};

export function MarkdownMessage({ content }: { content: string }) {
  return (
    <div className="atlas-markdown cursor-text" data-no-drag>
      <ReactMarkdown
        remarkPlugins={[remarkGfm, remarkBreaks]}
        components={components}
        skipHtml
        urlTransform={safeUrlTransform}
      >
        {content}
      </ReactMarkdown>
    </div>
  );
}
