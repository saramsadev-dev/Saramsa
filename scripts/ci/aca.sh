#!/usr/bin/env bash
# Azure Container Apps helpers for the deploy workflows (.github/workflows/_deploy.yml).
# Needs an `az login` session and AZURE_RESOURCE_GROUP in the environment.
#
#   aca.sh current-image   <app>                    image the app runs now
#   aca.sh current-release <app>                    its RELEASE env var ("" if none)
#   aca.sh deploy          <app> <image> <release>  new revision with that image, wait until ready
#   aca.sh wait-ready      <app> [timeout_s]        wait for the latest revision to be ready
#   aca.sh migrate         <job> <image>            run the migration job once with that image
#   aca.sh current-command <app>                    the container's command + args ("" = image CMD)
#   aca.sh require-command <app> <command...>       fail unless the container runs exactly that
#
# Images are passed by digest (repo@sha256:...) so what runs is exactly what was tested.
# `deploy` changes only the image (and RELEASE): the command/args set by infra/aca/main.bicep stay,
# which is how the worker runs the shared backend image as `python -m app.worker`.
set -euo pipefail

RG="${AZURE_RESOURCE_GROUP:?AZURE_RESOURCE_GROUP is not set}"

current_image() {
  az containerapp show -n "$1" -g "$RG" --query 'properties.template.containers[0].image' -o tsv
}

current_release() {
  az containerapp show -n "$1" -g "$RG" \
    --query "properties.template.containers[0].env[?name=='RELEASE'].value | [0]" -o tsv
}

wait_ready() {
  local app="$1" timeout="${2:-900}" start latest ready state health
  start=$(date +%s)
  while true; do
    latest=$(az containerapp show -n "$app" -g "$RG" --query properties.latestRevisionName -o tsv)
    ready=$(az containerapp show -n "$app" -g "$RG" --query properties.latestReadyRevisionName -o tsv)
    read -r state health < <(az containerapp revision show -n "$app" -g "$RG" --revision "$latest" \
      --query '[properties.provisioningState, properties.healthState]' -o tsv | tr '\t' ' ')
    echo "$app: latest=$latest ready=$ready provisioning=$state health=$health"
    if [ "$state" = "Failed" ] || [ "$health" = "Unhealthy" ]; then
      echo "::error title=Revision failed::$app revision $latest is $state/$health (see its system and console logs in Log Analytics)"
      return 1
    fi
    if [ "$latest" = "$ready" ] && [ "$state" = "Provisioned" ] && [ "$health" != "Unhealthy" ]; then
      return 0
    fi
    if [ $(( $(date +%s) - start )) -ge "$timeout" ]; then
      echo "::error title=Revision timeout::$app revision $latest not ready after ${timeout}s"
      return 1
    fi
    sleep 15
  done
}

deploy() {
  local app="$1" image="$2" release="$3"
  echo "Deploying $image to $app (release $release)"
  az containerapp update -n "$app" -g "$RG" --image "$image" --set-env-vars "RELEASE=$release" \
    --output none
  wait_ready "$app"
}

migrate() {
  local job="$1" image="$2" timeout="${3:-1800}" exec status start
  echo "Pointing migration job $job at $image"
  az containerapp job update -n "$job" -g "$RG" --image "$image" --output none
  exec=$(az containerapp job start -n "$job" -g "$RG" --query name -o tsv)
  echo "Started execution $exec"
  start=$(date +%s)
  while true; do
    status=$(az containerapp job execution show -n "$job" -g "$RG" --job-execution-name "$exec" \
      --query properties.status -o tsv)
    echo "Migration $exec: $status"
    case "$status" in
      Succeeded) return 0 ;;
      Failed|Degraded|Stopped)
        echo "::error title=Migration failed::execution $exec of $job ended $status. Nothing was rolled out; the previous release keeps serving."
        az containerapp job logs show -n "$job" -g "$RG" --execution "$exec" --tail 200 2>/dev/null || \
          echo "Logs: Log Analytics, ContainerAppConsoleLogs_CL | where ContainerJobName_s == '$job'"
        return 1 ;;
    esac
    if [ $(( $(date +%s) - start )) -ge "$timeout" ]; then
      echo "::error title=Migration timeout::execution $exec still $status after ${timeout}s; stop it with az containerapp job stop"
      return 1
    fi
    sleep 10
  done
}

current_command() {
  az containerapp show -n "$1" -g "$RG" --query 'properties.template.containers[0].{c:command,a:args}' -o json     | jq -r '((.c // []) + (.a // [])) | join(" ")'
}

# The worker runs the backend image with a command override. Without it the image's default CMD
# (the API: startup.sh + gunicorn) would start in the worker app, so refuse to deploy.
require_command() {
  local app="$1"; shift
  local want="$*" have
  have=$(current_command "$app")
  if [ "$have" != "$want" ]; then
    echo "::error title=$app command::$app runs '${have:-<image CMD>}', expected '$want'. Re-run infra/aca/main.bicep (it sets the worker's command), see docs/deployment.md."
    return 1
  fi
  echo "$app command: $have"
}

cmd="${1:-}"; shift || true
case "$cmd" in
  current-image)   current_image "$@" ;;
  current-release) current_release "$@" ;;
  deploy)          deploy "$@" ;;
  wait-ready)      wait_ready "$@" ;;
  migrate)         migrate "$@" ;;
  current-command) current_command "$@" ;;
  require-command) require_command "$@" ;;
  *) echo "usage: aca.sh {current-image|current-release|deploy|wait-ready|migrate|current-command|require-command} ..." >&2; exit 2 ;;
esac
