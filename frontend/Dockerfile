FROM node:24.24.0-bookworm-slim AS dependencies
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci

FROM dependencies AS build
COPY . .
ARG VITE_ALLOW_REGISTRATION=true
ARG VITE_STUDY_FORM_URL=
RUN npm run build

FROM nginx:stable-alpine AS production
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html

FROM dependencies AS development
COPY . .
CMD ["npm", "run", "dev", "--", "--host"]
