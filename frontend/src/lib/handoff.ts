/**
 * One message for the page that replaces this one: the desktop and the cabinet
 * are separate documents, and a toast dies with the document that raised it
 * (#501).
 */
const KEY = 'rommarcade.handoff'

export function leaveMessage(message: string): void {
  try {
    sessionStorage.setItem(KEY, message)
  } catch {
    /* storage is off: the message is lost, nothing else */
  }
}

/** The message left for this page, once. */
export function takeMessage(): string {
  try {
    const message = sessionStorage.getItem(KEY) ?? ''
    sessionStorage.removeItem(KEY)
    return message
  } catch {
    return ''
  }
}
