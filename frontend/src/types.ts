// Shapes of the JSON the API returns. They mirror backend/app/schemas.py.

export interface Health {
  status: string
  database: string
}
