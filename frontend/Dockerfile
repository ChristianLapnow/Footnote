# Development image: runs the Vite dev server for docker compose.
#
# Production does not put the web app in a container. `npm run build` turns it
# into static files, and Azure Static Web Apps serves those files directly.

FROM node:24-alpine

WORKDIR /app

# Install dependencies first so Docker can cache them between code changes.
COPY package.json package-lock.json ./
RUN npm ci

COPY . .

EXPOSE 5173
CMD ["npm", "run", "dev"]
