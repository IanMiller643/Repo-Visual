import { useEffect, useState } from "react";
import { listUsers, type User } from "../api/users";

export function useUsers(): User[] {
  const [users, setUsers] = useState<User[]>([]);
  useEffect(() => {
    listUsers().then(setUsers);
  }, []);
  return users;
}
