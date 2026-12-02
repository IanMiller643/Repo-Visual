export function formatName(user: { email: string }) {
  return user.email.split("@")[0];
}
