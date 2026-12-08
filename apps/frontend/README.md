This is a [Next.js](https://nextjs.org) project bootstrapped with [`create-next-app`](https://nextjs.org/docs/app/api-reference/cli/create-next-app).

## Getting Started

First, run the development server:

```bash
npm run dev
# or
yarn dev
# or
pnpm dev
# or
bun dev
```

Open [http://localhost:3000](http://localhost:3000) with your browser to see the result.

You can start editing the page by modifying `app/page.tsx`. The page auto-updates as you edit the file.

This project uses [`next/font`](https://nextjs.org/docs/app/building-your-application/optimizing/fonts) to automatically optimize and load [Geist](https://vercel.com/font), a new font family for Vercel.

## Sheheri settings

`.env.local` (see `.env.example`):

- `NEXT_PUBLIC_API_BASE_URL`: the API, ending in `/api`. It is fixed into the
  build, so set it before `npm run build`; a build without it calls
  `http://localhost:8000/api` on each visitor's own computer.
- `NEXT_PUBLIC_MEDIA_HOSTS`: extra https hosts allowed to serve images (keep in
  step with the API's `MEDIA_URL_HOSTS`). This server's `/uploads/`, Cloudinary
  and the demo's Unsplash photos are always allowed; images from any other
  address are not shown.

**The app and the API must be on the same site.** The session cookie is
`SameSite=Lax`, so browsers only send it to an API on the same registrable
domain: `sheheri.app` with `api.sheheri.app` works, `sheheri.vercel.app` with
`sheheri.onrender.com` does not (every visit would create a new anonymous
account). Locally, use one host name everywhere: open `http://localhost:3000`,
with the API at `http://localhost:8000` and the backend's `FRONTEND_BASE_URL`
and `GOOGLE_REDIRECT_URI` on `localhost` too (not `127.0.0.1`). If the cookie is
not kept, the app now says so instead of quietly starting a new account.

`next.config.ts` sends security headers on every page: a Content Security
Policy (scripts and styles only from the app itself, network calls only to the
API and the map tiles, no framing by other sites), `X-Frame-Options`,
`X-Content-Type-Options`, `Referrer-Policy` and `Permissions-Policy`. If you add
a new outside service (fonts, analytics, another map), add its host there.

## Learn More

To learn more about Next.js, take a look at the following resources:

- [Next.js Documentation](https://nextjs.org/docs) - learn about Next.js features and API.
- [Learn Next.js](https://nextjs.org/learn) - an interactive Next.js tutorial.

You can check out [the Next.js GitHub repository](https://github.com/vercel/next.js) - your feedback and contributions are welcome!

## Deploy on Vercel

The easiest way to deploy your Next.js app is to use the [Vercel Platform](https://vercel.com/new?utm_medium=default-template&filter=next.js&utm_source=create-next-app&utm_campaign=create-next-app-readme) from the creators of Next.js.

Check out our [Next.js deployment documentation](https://nextjs.org/docs/app/building-your-application/deploying) for more details.
