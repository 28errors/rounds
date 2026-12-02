{{/* Chart name, optionally overridden. */}}
{{- define "rounds.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{- define "rounds.fullname" -}}
{{- if .Values.fullnameOverride }}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- $name := default .Chart.Name .Values.nameOverride }}
{{- if contains $name .Release.Name }}
{{- .Release.Name | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" }}
{{- end }}
{{- end }}
{{- end }}

{{- define "rounds.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{- end }}

{{- define "rounds.labels" -}}
helm.sh/chart: {{ include "rounds.chart" . }}
{{ include "rounds.selectorLabels" . }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}

{{- define "rounds.selectorLabels" -}}
app.kubernetes.io/name: {{ include "rounds.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{/* Call with (dict "root" $ "component" "api"); component keeps selectors distinct. */}}
{{- define "rounds.componentLabels" -}}
{{ include "rounds.labels" .root }}
app.kubernetes.io/component: {{ .component }}
{{- end }}

{{- define "rounds.componentSelectorLabels" -}}
{{ include "rounds.selectorLabels" .root }}
app.kubernetes.io/component: {{ .component }}
{{- end }}

{{- define "rounds.configMapName" -}}
{{- printf "%s-config" (include "rounds.fullname" .) -}}
{{- end }}

{{- define "rounds.secretName" -}}
{{- if .Values.secrets.existingSecret }}
{{- .Values.secrets.existingSecret }}
{{- else }}
{{- printf "%s-secret" (include "rounds.fullname" .) }}
{{- end }}
{{- end }}

{{/* Service names below are fixed by the plan, so the URLs are too. */}}
{{- define "rounds.databaseUrl" -}}
{{- printf "postgresql+psycopg://%s:%s@rounds-postgres:5432/%s" .Values.postgres.auth.username (.Values.postgres.auth.password | urlquery) .Values.postgres.auth.database -}}
{{- end }}

{{- define "rounds.redisUrl" -}}
{{- printf "redis://rounds-redis:6379/0" -}}
{{- end }}

{{/* Env shared by the api container and its migration initContainer. */}}
{{- define "rounds.apiEnv" -}}
- name: DATABASE_URL
  value: {{ include "rounds.databaseUrl" . | quote }}
- name: REDIS_URL
  value: {{ include "rounds.redisUrl" . | quote }}
- name: JWT_SECRET
  valueFrom:
    secretKeyRef:
      name: {{ include "rounds.secretName" . }}
      key: JWT_SECRET
- name: WORKER_TOKEN
  valueFrom:
    secretKeyRef:
      name: {{ include "rounds.secretName" . }}
      key: WORKER_TOKEN
- name: CORS_ORIGINS
  valueFrom:
    configMapKeyRef:
      name: {{ include "rounds.configMapName" . }}
      key: CORS_ORIGINS
- name: SCAN_BASE_URL
  valueFrom:
    configMapKeyRef:
      name: {{ include "rounds.configMapName" . }}
      key: SCAN_BASE_URL
- name: COOKIE_SECURE
  valueFrom:
    configMapKeyRef:
      name: {{ include "rounds.configMapName" . }}
      key: COOKIE_SECURE
- name: ESCALATION_TIMEOUT_SECONDS
  valueFrom:
    configMapKeyRef:
      name: {{ include "rounds.configMapName" . }}
      key: ESCALATION_TIMEOUT_SECONDS
{{- end }}
