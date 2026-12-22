import createMiddleware from "next-intl/middleware";

import { routing } from "./i18n/routing";

export default createMiddleware(routing);

export const config = {
  // Everything except the API proxy, Next internals and static files gets a locale prefix.
  matcher: ["/((?!api|_next|_vercel|.*\\..*).*)"],
};
