import service from './index'

/**
 * Stored consumer verdict of a simulation (read-only). Rejects with 404 when none exists.
 * @param {string} simulationId
 */
export const getVerdict = (simulationId) => {
  return service.get(`/consumer/verdict/${simulationId}`)
}
