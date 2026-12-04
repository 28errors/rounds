FROM node:24-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
ARG VITE_DEV_TOOLS=
ENV VITE_DEV_TOOLS=$VITE_DEV_TOOLS
RUN npm run build

# Floating stable tag + the CI image job's pull:true keep the alpine base patched
# (the Trivy HIGH/CRITICAL gate enforces it); apk upgrade closes the remaining lag.
FROM nginx:stable-alpine
RUN apk upgrade --no-cache
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
