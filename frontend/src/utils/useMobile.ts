import { onBeforeUnmount, ref } from 'vue'

/** 与 mobile.scss 的手机断点保持一致。 */
export function useMobile() {
  const query = window.matchMedia('(max-width: 767px)')
  const mobile = ref(query.matches)
  const update = () => {
    mobile.value = query.matches
  }
  query.addEventListener('change', update)
  onBeforeUnmount(() => query.removeEventListener('change', update))
  return mobile
}
