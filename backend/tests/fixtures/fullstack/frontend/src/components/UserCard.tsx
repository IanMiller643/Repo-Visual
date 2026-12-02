import { formatName } from "@/utils/format";
import type { User } from "@/api/users";

export default function UserCard({ user }: { user: User }) {
  return <div className="card">{formatName(user)}</div>;
}
