import { NextRequest, NextResponse } from "next/server";

const CLERK_KEY = process.env.NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY || "";
const USE_CLERK = CLERK_KEY.startsWith("pk_live_") || CLERK_KEY.startsWith("pk_test_Y2xl") === false && (CLERK_KEY.startsWith("pk_live_") || (CLERK_KEY.startsWith("pk_test_") && CLERK_KEY.length > 20));

// When Clerk is not configured (demo mode), allow all routes
export default async function middleware(request: NextRequest) {
  if (!USE_CLERK) {
    return NextResponse.next();
  }

  // Dynamic import Clerk middleware only when key is real
  const { clerkMiddleware, createRouteMatcher } = await import("@clerk/nextjs/server");

  const isPublicRoute = createRouteMatcher([
    "/",
    "/demo(.*)",
    "/pricing",
    "/sign-in(.*)",
    "/sign-up(.*)",
    "/api/webhooks(.*)",
    "/api/demo(.*)",
  ]);

  return clerkMiddleware(async (auth, req) => {
    if (!isPublicRoute(req)) {
      await auth.protect();
    }
  })(request, {} as never);
}

export const config = {
  matcher: [
    "/((?!_next|[^?]*\.(?:html?|css|js(?!on)|jpe?g|webp|png|gif|svg|ttf|woff2?|ico|csv|docx?|xlsx?|zip|webmanifest)).*)",
    "/(api|trpc)(.*)",
  ],
};
