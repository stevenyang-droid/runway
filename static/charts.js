// The real Chart.js distribution is served locally so the charts work offline.
Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
const currency = new Intl.NumberFormat("en-US", {style: "currency", currency: "USD"});
for (const canvas of document.querySelectorAll("canvas[data-kind]")) {
    const data = JSON.parse(document.getElementById(canvas.id + "-data").textContent);
    const spending = canvas.dataset.kind === "spending";
    const datasets = [
        {label: "Actual", data: data.actual, borderColor: "#197462", backgroundColor: "#197462", pointRadius: 2},
        {label: spending ? "Forecast" : "Predicted", data: spending ? data.expected : data.predicted,
         borderColor: "#9a5719", backgroundColor: "#c7833e", borderDash: [6, 4], pointRadius: 2}
    ];
    if (spending) {
        datasets.push({label: "Budget", data: data.labels.map(() => data.budget), borderColor: "#697673",
                       backgroundColor: "#697673", borderDash: [2, 4], pointRadius: 0, borderWidth: 1.5});
    }
    new Chart(canvas, {
        type: spending ? "line" : "bar",
        data: {labels: data.labels, datasets},
        options: {
            responsive: true, maintainAspectRatio: false, animation: false,
            interaction: {mode: "index", intersect: false},
            plugins: {
                legend: {position: "bottom", labels: {boxWidth: 13, boxHeight: 3, padding: 16}},
                tooltip: {callbacks: {label: item => item.dataset.label + ": " + currency.format(item.parsed.y)}}
            },
            scales: {
                x: {grid: {display: false}, ticks: {maxTicksLimit: 6, maxRotation: 0, callback: function (value) {
                    return this.getLabelForValue(value).slice(5);
                }}},
                y: {beginAtZero: true, grid: {color: "#e2e8e5"}, ticks: {maxTicksLimit: 6, callback: v => "$" + v.toLocaleString()}}
            }
        }
    });
}
