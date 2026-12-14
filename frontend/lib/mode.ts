// Samples need an explicit "mock" in a development build. A missing or
// misspelled value, and every production build, uses the real API.
const development = process.env.NODE_ENV !== "production";

export const mockContent = development && process.env.PORTFOLIO_CONTENT_SOURCE === "mock";
export const mockChat = development && process.env.NEXT_PUBLIC_CHAT_MODE === "mock";
