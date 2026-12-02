import { api } from "./client";

export interface User {
  id: number;
  email: string;
}

export const listUsers = () => api.get<User[]>("/users/").then((r) => r.data);

export async function getUser(id: number) {
  return (await api.get<User>(`/users/${id}`)).data;
}
