import UserCard from "../components/UserCard";
import { useUsers } from "@/hooks/useUsers";
import type { User } from "@/api/users";

export function UsersPage() {
  const users: User[] = useUsers();
  return <div>{users.map((u) => <UserCard key={u.id} user={u} />)}</div>;
}
