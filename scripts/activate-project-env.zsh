# Project-isolated caches + Python venv (zsh)
# Usage (프로젝트 루트):
#   source scripts/activate-project-env.zsh

activate_project_env() {
  local _em_file="${(%):-%x}"

  if [[ "${_em_file}" == "zsh" || "${_em_file}" == "-" || -z "${_em_file}" ]]; then
    _em_file="${PWD}/scripts/activate-project-env.zsh"
  fi

  if [[ ! -f "${_em_file}" ]]; then
    echo "scripts/activate-project-env.zsh 를 찾을 수 없습니다. 프로젝트 루트에서 source 하세요." >&2
    return 1
  fi

  local _script_dir _venv_dir
  _script_dir="$(cd "${_em_file:h}" && pwd)"
  export PROJECT_ROOT="$(cd "${_script_dir}/.." && pwd)"

  export HF_HOME="${PROJECT_ROOT}/.cache/huggingface"
  export HF_HUB_CACHE="${PROJECT_ROOT}/.cache/huggingface/hub"
  export SENTENCE_TRANSFORMERS_HOME="${PROJECT_ROOT}/.cache/sentence-transformers"
  export TORCH_HOME="${PROJECT_ROOT}/.cache/torch"
  export PIP_CACHE_DIR="${PROJECT_ROOT}/.cache/pip"
  export npm_config_cache="${PROJECT_ROOT}/.cache/npm"

  mkdir -p \
    "${HF_HOME}" \
    "${HF_HUB_CACHE}" \
    "${SENTENCE_TRANSFORMERS_HOME}" \
    "${TORCH_HOME}" \
    "${PIP_CACHE_DIR}" \
    "${npm_config_cache}"

  _venv_dir="${PROJECT_ROOT}/backend/.venv"
  if [[ -n "${VIRTUAL_ENV}" && "${VIRTUAL_ENV}" == "${_venv_dir}" ]]; then
    :
  elif [[ -f "${_venv_dir}/bin/activate" ]]; then
    # shellcheck source=/dev/null
    source "${_venv_dir}/bin/activate"
  else
    echo "경고: ${_venv_dir}/bin/activate 없음 — python3 -m venv backend/.venv 후 pip install" >&2
  fi

  echo "프로젝트 환경 활성화: ${PROJECT_ROOT}"
  echo "  Python: $(command -v python 2>/dev/null || echo 'not in PATH')"
  echo "  캐시:   ${PROJECT_ROOT}/.cache/"

  return 0
}

activate_project_env